"""Fetch one month of NL new passenger-car registrations from the RDW SODA API.

Filtered by registration month — NOT a bulk download (SPEC §5). Writes immutable
raw JSON under data/raw/rdw/<period>/ (git-ignored); the nl.py loader transforms
it offline.

"New registration" rule (NL): a passenger car (`voertuigsoort = Personenauto`)
whose **first-admission date** `datum_eerste_toelating` falls in the target month.
This is the SPEC §10 "first-admission date in the target month" definition and
excludes imported-used cars (their first admission is in an earlier period — they
enter the NL register later via `datum_eerste_tenaamstelling_in_nederland`). We
also count the excluded imported-used set for the report.

Powertrain lives in a separate dataset (brandstof, 8ys7-d773), joined on kenteken
in batches (no cross-dataset SoQL join exists).

Usage:  python scripts/fetch_rdw.py 2026-04
"""
from __future__ import annotations

import json
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VEHICLES = "https://opendata.rdw.nl/resource/m9d7-ebf2.json"
BRANDSTOF = "https://opendata.rdw.nl/resource/8ys7-d773.json"
VEHICLE_FIELDS = (
    "kenteken,merk,handelsbenaming,inrichting,europese_voertuigcategorie,"
    "datum_eerste_toelating,datum_eerste_tenaamstelling_in_nederland"
)
FUEL_FIELDS = "kenteken,brandstof_volgnummer,brandstof_omschrijving,klasse_hybride_elektrisch_voertuig"
BATCH = 400  # kentekens per brandstof request


def _get(url: str, params: dict) -> list[dict]:
    q = urllib.parse.urlencode(params, quote_via=urllib.parse.quote)
    req = urllib.request.Request(f"{url}?{q}", headers={"User-Agent": "china-evs-in-eu/0.1"})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=90) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception as e:  # noqa: BLE001
            if attempt == 3:
                raise
            time.sleep(2 * (attempt + 1))
            print(f"   retry {attempt+1} after error: {e}", file=sys.stderr)
    return []


def fetch_vehicles(month_start: str, month_end: str) -> list[dict]:
    where = (f"voertuigsoort='Personenauto' AND "
             f"datum_eerste_toelating between '{month_start}' and '{month_end}'")
    rows, offset = [], 0
    while True:
        page = _get(VEHICLES, {"$select": VEHICLE_FIELDS, "$where": where,
                               "$limit": 50000, "$offset": offset, "$order": "kenteken"})
        rows.extend(page)
        print(f"   vehicles: +{len(page)} (total {len(rows)})")
        if len(page) < 50000:
            break
        offset += 50000
    return rows


def fetch_fuel(kentekens: list[str]) -> list[dict]:
    rows = []
    for i in range(0, len(kentekens), BATCH):
        chunk = kentekens[i:i + BATCH]
        in_list = ",".join("'" + k + "'" for k in chunk)
        page = _get(BRANDSTOF, {"$select": FUEL_FIELDS,
                                "$where": f"kenteken in ({in_list})", "$limit": 50000})
        rows.extend(page)
        if (i // BATCH) % 10 == 0:
            print(f"   fuel: batch {i//BATCH+1}/{(len(kentekens)+BATCH-1)//BATCH}, rows {len(rows)}")
    return rows


def count(url: str, where: str) -> int:
    return int(_get(url, {"$select": "count(kenteken)", "$where": where})[0]["count_kenteken"])


def main() -> None:
    period = sys.argv[1] if len(sys.argv) > 1 else "2026-04"
    y, m = period.split("-")
    ms, me = f"{y}{m}01", f"{y}{m}31"
    out = ROOT / "data/raw/rdw" / period
    out.mkdir(parents=True, exist_ok=True)

    print(f"[1/3] vehicles: new Personenauto, first-admission {period}")
    vehicles = fetch_vehicles(ms, me)
    kentekens = [v["kenteken"] for v in vehicles]
    (out / "vehicles.json").write_text(json.dumps(vehicles), encoding="utf-8")

    print(f"[2/3] brandstof for {len(kentekens):,} kentekens (batched)")
    fuel = fetch_fuel(kentekens)
    (out / "brandstof.json").write_text(json.dumps(fuel), encoding="utf-8")

    print("[3/3] imported-used count (registered in NL this month, admitted earlier)")
    imported_used = count(VEHICLES,
        f"voertuigsoort='Personenauto' AND "
        f"datum_eerste_tenaamstelling_in_nederland between '{ms}' and '{me}' AND "
        f"datum_eerste_toelating < '{ms}'")

    meta = {"period": period, "vintage": "2026-06-15", "source": "rdw",
            "new_rule": "voertuigsoort=Personenauto AND datum_eerste_toelating in month",
            "n_vehicles_new": len(vehicles), "n_fuel_rows": len(fuel),
            "n_imported_used_excluded": imported_used,
            "datasets": {"vehicles": "m9d7-ebf2", "brandstof": "8ys7-d773"}}
    (out / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    print(f"done -> {out}")
    print(json.dumps(meta, indent=2))


if __name__ == "__main__":
    main()
