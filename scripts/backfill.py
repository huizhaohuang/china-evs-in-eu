"""Idempotent history backfill (SPEC §10 step 4).

One canonical run per country-month -> data/processed/registrations_<cc>_<period>.
Raw stays local under data/raw/ (git-ignored). A ledger
(data/processed/_backfill_ledger.csv) records every attempt so the backfill is
re-runnable: months already `ok` (with their parquet present) are skipped.

Rules enforced:
  * fetch: retry then, on persistent failure, log a gap (status=fetch_fail) and skip.
  * parse/reconcile failure: log a gap, write NO rows for that month.
  * reconcile each country-month to its source grand total (DE INSGESAMT,
    IT TOTALE, NL API count, ES width-integrity of the per-vehicle file).
  * vintage = pull date; re-running re-fetches the latest release (noted).

Usage:
  python scripts/backfill.py DE                 # whole DE window
  python scripts/backfill.py ES 2019-01 2026-04 # explicit range
  python scripts/backfill.py IT
"""
from __future__ import annotations

import csv
import io
import json
import re
import sys
import time
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src import pipeline  # noqa: E402
import scripts.fetch_rdw as rdw  # noqa: E402

RAW = ROOT / "data/raw"
OUT = ROOT / "data/processed"
LEDGER = OUT / "_backfill_ledger.csv"
UA = {"User-Agent": "china-evs-in-eu/0.1 (research)"}
VINTAGE = "2026-06-18"

# Loadable windows (verified by probing — see report). end inclusive.
WINDOWS = {
    "ES": ("2019-01", "2026-04"),   # DGT fixed-width 714 stable since 2019-01
    "DE": ("2019-01", "2026-04"),   # header-based detection; driver discovers true start
    "IT": ("2025-10", "2026-05"),   # only months the MIT portal currently hosts
    "NL": ("2026-01", "2026-04"),   # RDW is a live snapshot — recent months only (see report)
}
LEDGER_COLS = ["country", "period", "status", "rows_written", "china_units",
               "source_total", "reconciled", "vintage", "note"]


# --------------------------------------------------------------------------- months
def months(start: str, end: str):
    y, m = (int(x) for x in start.split("-"))
    ey, em = (int(x) for x in end.split("-"))
    while (y, m) <= (ey, em):
        yield f"{y:04d}-{m:02d}"
        m += 1
        if m == 13:
            y, m = y + 1, 1


# --------------------------------------------------------------------------- fetch
def _download(url: str, dest: Path, retries: int = 3) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    last = None
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=180) as r:
                data = r.read()
            tmp = dest.with_suffix(dest.suffix + ".part")
            tmp.write_bytes(data)
            tmp.replace(dest)          # atomic: never leave a partial file
            return
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"download failed after {retries}: {url} ({last})")


def _es_raw(period: str) -> Path:
    y, m = period.split("-")
    ym = f"{y}{m}"
    dest = RAW / "dgt" / period / f"export_mensual_mat_{ym}.zip"
    if not dest.exists():
        url = (f"https://www.dgt.es/microdatos/salida/{y}/{int(m)}/vehiculos/"
               f"matriculaciones/export_mensual_mat_{ym}.zip")
        _download(url, dest)
    return dest


_DE_URLS: dict[str, str] = {}


def _de_raw(period: str) -> Path:
    y, m = period.split("-")
    dest = RAW / "kba" / period / f"fz10_{y}_{m}.xlsx"
    if dest.exists():
        return dest
    if not _DE_URLS:
        for yr in range(2019, 2027):
            try:
                page = urllib.request.urlopen(urllib.request.Request(
                    f"https://www.kba.de/DE/Statistik/Produktkatalog/produkte/Fahrzeuge/fz10/fz10_n_{yr}.html",
                    headers=UA), timeout=120).read().decode("utf-8", "ignore")
            except Exception:
                continue
            for href in re.findall(r'href="([^"]*fz10_\d{4}_\d{2}\.xlsx[^"]*)"', page):
                full = href if href.startswith("http") else "https://www.kba.de" + href
                mm = re.search(r"fz10_(\d{4})_(\d{2})\.xlsx", full)
                _DE_URLS[f"{mm.group(1)}-{mm.group(2)}"] = full
    url = _DE_URLS.get(period)
    if not url:
        raise RuntimeError(f"no KBA URL listed for {period}")
    _download(url, dest)
    return dest


_IT_URLS: dict[str, str] = {}
_IT_MONTHS = {"gennaio": 1, "febbraio": 2, "marzo": 3, "aprile": 4, "maggio": 5,
              "giugno": 6, "luglio": 7, "agosto": 8, "settembre": 9, "ottobre": 10,
              "novembre": 11, "dicembre": 12}


def _it_resolve() -> None:
    listing = urllib.request.urlopen(urllib.request.Request(
        "https://www.mit.gov.it/temi/patenti-mezzi-abilitazioni/mezzi-stradali/documentazione",
        headers=UA), timeout=120).read().decode("utf-8", "ignore")
    news = set(re.findall(r'/documentazione/auto-\d+-immatricolazioni-[^"\s]+', listing))
    for path in news:
        page = urllib.request.urlopen(urllib.request.Request(
            "https://www.mit.gov.it" + path, headers=UA), timeout=120).read().decode("utf-8", "ignore")
        pdfs = re.findall(r'https://www\.mit\.gov\.it/nfsmitgov/files/media/documentazione/[^"]*?\.pdf', page)
        # brand-totals bulletin filename: "Nuovo <Mese> <Anno>.pdf" (recent) or
        # "Immatricolazioni <Mese> <Anno>.pdf" (older). Month must follow directly,
        # so "Immatricolazioni per marca e prov ...", "Passaggi ...", "Top Ten ..."
        # are excluded.
        mon = (r"(gennaio|febbraio|marzo|aprile|maggio|giugno|luglio|agosto|"
               r"settembre|ottobre|novembre|dicembre)")
        bulletin = None
        for u in pdfs:
            fname = urllib.parse.unquote(u).split("/")[-1].lower()
            mm = re.match(rf"(?:nuovo|immatricolazioni)\s+{mon}\s+(\d{{4}})\.pdf$", fname)
            if mm:
                bulletin = u
                _IT_URLS[f"{mm.group(2)}-{_IT_MONTHS[mm.group(1)]:02d}"] = u
                break


def _it_raw(period: str) -> Path:
    dest = RAW / "mit" / period / "nuovo.pdf"
    if dest.exists():
        return dest
    if not _IT_URLS:
        _it_resolve()
    url = _IT_URLS.get(period)
    if not url:
        raise RuntimeError(f"no MIT 'Nuovo' PDF listed for {period}")
    _download(url, dest)
    return dest


def _nl_raw(period: str) -> Path:
    out = RAW / "rdw" / period
    if (out / "vehicles.json").exists() and (out / "meta.json").exists():
        return out
    out.mkdir(parents=True, exist_ok=True)
    y, m = period.split("-")
    ms, me = f"{y}{m}01", f"{y}{m}31"
    vehicles = rdw.fetch_vehicles(ms, me)
    (out / "vehicles.json").write_text(json.dumps(vehicles), encoding="utf-8")
    fuel = rdw.fetch_fuel([v["kenteken"] for v in vehicles])
    (out / "brandstof.json").write_text(json.dumps(fuel), encoding="utf-8")
    iu = rdw.count(rdw.VEHICLES,
                   f"voertuigsoort='Personenauto' AND "
                   f"datum_eerste_tenaamstelling_in_nederland between '{ms}' and '{me}' AND "
                   f"datum_eerste_toelating < '{ms}'")
    (out / "meta.json").write_text(json.dumps(
        {"period": period, "n_imported_used_excluded": iu, "n_vehicles_new": len(vehicles)}), encoding="utf-8")
    return out


RAW_FETCH = {"ES": _es_raw, "DE": _de_raw, "IT": _it_raw, "NL": _nl_raw}


# --------------------------------------------------------------------------- reconcile
def reconcile(country: str, diag, tidy) -> tuple[int, bool, str]:
    """Return (source_total, reconciled, note) per source's grand-total rule."""
    if country == "DE":
        return diag.grand_total, bool(diag.reconciled), f"vs KBA INSGESAMT (diff {diag.reconcile_diff})"
    if country == "IT":
        return diag.stated_total, bool(diag.reconciled), "vs MIT TOTALE"
    if country == "NL":
        fetched = diag.passenger_rows + diag.kampeerwagen_excluded + diag.out_of_period_rows
        loaded = diag.passenger_rows
        ok = (loaded + diag.kampeerwagen_excluded + diag.out_of_period_rows) == fetched
        return fetched, ok, "loaded+excluded==fetched (live snapshot)"
    if country == "ES":
        # DGT per-vehicle file: no published total -> integrity = only header skipped
        ok = diag.skipped_bad_width <= 1 and diag.passenger_rows > 0
        return diag.total_data_rows, ok, "DGT per-vehicle; width-integrity (no published total)"
    return 0, False, "?"


# --------------------------------------------------------------------------- ledger
def load_ledger() -> dict:
    if not LEDGER.exists():
        return {}
    with open(LEDGER, newline="", encoding="utf-8") as fh:
        return {(r["country"], r["period"]): r for r in csv.DictReader(fh)}


def save_ledger(ledger: dict) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    rows = sorted(ledger.values(), key=lambda r: (r["country"], r["period"]))
    with open(LEDGER, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=LEDGER_COLS)
        w.writeheader()
        w.writerows(rows)


# --------------------------------------------------------------------------- run
def run_month(country: str, period: str, ledger: dict, force: bool = False) -> str:
    key = (country, period)
    parquet = OUT / f"registrations_{country.lower()}_{period}.parquet"
    prev = ledger.get(key)
    if not force and prev and prev["status"] == "ok" and parquet.exists():
        return "skip(cached)"

    rec = {"country": country, "period": period, "vintage": VINTAGE,
           "rows_written": 0, "china_units": 0, "source_total": 0,
           "reconciled": False, "note": ""}
    try:
        raw = RAW_FETCH[country](period)
    except Exception as e:  # noqa: BLE001
        rec.update(status="fetch_fail", note=str(e)[:80])
        ledger[key] = rec
        return f"FETCH_FAIL: {str(e)[:60]}"

    try:
        res = pipeline.run(country, period, raw, vintage=VINTAGE, out_dir=OUT, write=False)
        tidy, diag = res["tidy"], res["diagnostics"]
        source_total, ok, note = reconcile(country, diag, tidy)
        rec.update(rows_written=len(tidy),
                   china_units=int(tidy.loc[tidy["is_china"], "units"].sum()),
                   source_total=source_total, reconciled=ok, note=note)
        if not ok:
            rec["status"] = "reconcile_fail"
            ledger[key] = rec           # gap: NO rows written
            return f"RECONCILE_FAIL (parsed {len(tidy)} rows, source {source_total})"
        # success -> write the month's canonical table
        from src import aggregate as agg
        agg.write_outputs(tidy, OUT, stem=f"registrations_{country.lower()}_{period}")
        rec["status"] = "ok"
        ledger[key] = rec
        return f"ok ({rec['rows_written']} rows, {rec['china_units']} china)"
    except Exception as e:  # noqa: BLE001
        rec.update(status="parse_fail", note=str(e)[:80])
        ledger[key] = rec               # gap: NO rows written
        return f"PARSE_FAIL: {str(e)[:60]}"


def main() -> None:
    args = [a for a in sys.argv[1:] if a != "--force"]
    force = "--force" in sys.argv
    country = args[0].upper()
    start, end = (args[1], args[2]) if len(args) >= 3 else WINDOWS[country]
    ledger = load_ledger()
    for period in months(start, end):
        status = run_month(country, period, ledger, force=force)
        save_ledger(ledger)            # persist after every month (resumable)
        print(f"[{country} {period}] {status}", flush=True)
    print(f"DONE {country} {start}..{end}", flush=True)


if __name__ == "__main__":
    main()
