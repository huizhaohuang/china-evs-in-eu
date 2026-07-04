"""NL loader: RDW open data (SODA API) -> canonical Registration rows.

Source: RDW Gekentekende voertuigen (id `rdw`, CC-0). Two datasets, joined on
`kenteken`: vehicles (`m9d7-ebf2`) + fuel (`brandstof`, `8ys7-d773`). The fetch is
done by scripts/fetch_rdw.py (filtered by month, NOT bulk) into immutable raw JSON
under data/raw/rdw/<period>/; this loader transforms that offline.

NL-specific decisions (re-verified per SPEC §5 — do NOT clone Spain's rules):

1. **"New registration" = first admission in the target month.** We keep only
   passenger cars (`voertuigsoort=Personenauto`) whose `datum_eerste_toelating`
   falls in the period. Imported-used cars (first admitted abroad in an earlier
   period, entering the NL register later via
   `datum_eerste_tenaamstelling_in_nederland`) are therefore excluded by
   construction. All emitted rows are `reg_basis="new"`.

2. **Powertrain from the fuel dataset, not a single field.** Per kenteken we read
   the fuel rows and the `klasse_hybride_elektrisch_voertuig`:
     - `OVC-HEV`  (off-vehicle-charging hybrid) -> PHEV
     - `NOVC-HEV` (non-plug hybrid)             -> HEV
     - `*-FCHV`   (fuel-cell hybrid, hydrogen)  -> other
     - fuels == {Elektriciteit} only            -> BEV
     - else (Benzine/Diesel/LPG/...)            -> other
   The token (klasse if present, else the sorted fuel set) is resolved via
   ref/powertrain_map.csv. **EREV cannot be separated from PHEV in NL** — RDW has
   no range-extender class, so range-extenders (e.g. Voyah Free) fall under
   `OVC-HEV` -> PHEV. Expect EREV == 0 here; this differs from ES (which has an
   explicit REEV category). Likewise full hybrids are flagged via NOVC-HEV, so HEV
   *is* identifiable in NL (unlike a fuel-only view).

3. **Motorhomes**: RDW registers `kampeerwagen` as `Personenauto`; we drop them as
   out-of-scope (SPEC §2 passenger cars only). They are ICE-only, so tiers are
   unaffected; the count is reported.
"""
from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from ..normalize import (
    BrandRule,
    load_brands,
    load_powertrain_map,
    normalize_brand,
    normalize_powertrain,
)
from ..schema import CANONICAL_COLUMNS

SOURCE = "rdw"
COUNTRY = "NL"
EXCLUDE_INRICHTING = {"kampeerwagen"}  # motorhomes mis-classed as Personenauto
# klasse priority: plug-in beats full-hybrid beats fuel-cell when several appear.
_KLASSE_PRIORITY = ("OVC-HEV", "NOVC-HEV", "OVC-FCHV", "NOVC-FCHV")


@dataclass
class Diagnostics:
    period: str
    total_vehicle_rows: int = 0
    kampeerwagen_excluded: int = 0
    passenger_rows: int = 0
    out_of_period_rows: int = 0
    imported_used_excluded: int = 0   # from fetch meta (reported, not loaded)
    no_fuel_row: int = 0
    unmapped_powertrain: dict = field(default_factory=dict)
    unmapped_merk: dict = field(default_factory=dict)   # Merk -> count, is_china=False
    china_rows: int = 0


def compose_powertrain_raw(fuels: set[str], klasses: set[str]) -> str:
    """Single native token for NL (see module docstring)."""
    for k in _KLASSE_PRIORITY:
        if k in klasses:
            return k
    if fuels == {"Elektriciteit"}:
        return "Elektriciteit"
    return "+".join(sorted(f for f in fuels if f)) or "(no-fuel-row)"


def _toelating_period(yyyymmdd: str) -> str:
    s = (yyyymmdd or "").strip()
    return f"{s[0:4]}-{s[4:6]}" if len(s) == 8 and s.isdigit() else ""


def load(
    raw_dir: str | Path,
    *,
    period: str,
    vintage: str,
    brands_csv: str | Path = "ref/brands.csv",
    powertrain_csv: str | Path = "ref/powertrain_map.csv",
) -> tuple[pd.DataFrame, Diagnostics]:
    """Transform one month of fetched RDW JSON into per-vehicle canonical rows."""
    raw_dir = Path(raw_dir)
    vehicles = json.loads((raw_dir / "vehicles.json").read_text(encoding="utf-8"))
    fuel = json.loads((raw_dir / "brandstof.json").read_text(encoding="utf-8"))
    meta = json.loads((raw_dir / "meta.json").read_text(encoding="utf-8"))
    rules: list[BrandRule] = load_brands(brands_csv)
    pmap = load_powertrain_map(powertrain_csv)
    diag = Diagnostics(period=period,
                       imported_used_excluded=int(meta.get("n_imported_used_excluded", 0)))

    # --- fold fuel rows -> per-kenteken fuels + hybrid classes ---
    fuels: dict[str, set] = defaultdict(set)
    klasses: dict[str, set] = defaultdict(set)
    for r in fuel:
        k = r["kenteken"]
        if (f := (r.get("brandstof_omschrijving") or "").strip()):
            fuels[k].add(f)
        if (kl := (r.get("klasse_hybride_elektrisch_voertuig") or "").strip()):
            klasses[k].add(kl)

    veh = pd.DataFrame(vehicles)
    diag.total_vehicle_rows = len(veh)
    for col in ("merk", "handelsbenaming", "inrichting", "datum_eerste_toelating"):
        veh[col] = veh.get(col, "").fillna("").astype(str).str.strip()

    # drop motorhomes; keep passenger cars
    is_camper = veh["inrichting"].str.lower().isin(EXCLUDE_INRICHTING)
    diag.kampeerwagen_excluded = int(is_camper.sum())
    veh = veh[~is_camper].copy()

    # enforce the new-registration rule (first admission in period)
    veh["row_period"] = veh["datum_eerste_toelating"].map(_toelating_period)
    in_period = veh["row_period"] == period
    diag.out_of_period_rows = int((~in_period).sum())
    veh = veh[in_period].copy()
    diag.passenger_rows = len(veh)

    # --- powertrain ---
    veh["powertrain_raw"] = [
        compose_powertrain_raw(fuels.get(k, set()), klasses.get(k, set()))
        for k in veh["kenteken"]
    ]
    diag.no_fuel_row = int((veh["powertrain_raw"] == "(no-fuel-row)").sum())
    pt_map = {}
    for token in veh["powertrain_raw"].unique():
        pt_map[token] = normalize_powertrain(COUNTRY, token, pmap).value
        if (COUNTRY, token.strip().lower()) not in pmap:
            diag.unmapped_powertrain[token] = int((veh["powertrain_raw"] == token).sum())
    veh["powertrain"] = veh["powertrain_raw"].map(pt_map)

    # --- brand (resolve on unique Merk; record those not in the China allow-list) ---
    binfo = {m: normalize_brand(m, rules) for m in veh["merk"].unique()}
    for m, info in binfo.items():
        if not info.is_china:
            diag.unmapped_merk[m] = int((veh["merk"] == m).sum())
    veh["brand"] = veh["merk"].map(lambda m: binfo[m].brand)
    veh["is_china"] = veh["merk"].map(lambda m: binfo[m].is_china)
    veh["china_group"] = veh["merk"].map(lambda m: binfo[m].group)
    veh["china_category"] = veh["merk"].map(
        lambda m: binfo[m].china_category.value if binfo[m].china_category else None)
    diag.china_rows = int(veh["is_china"].sum())

    out = pd.DataFrame({
        "country": COUNTRY,
        "period": period,
        "brand_raw": veh["merk"],
        "brand": veh["brand"],
        "is_china": veh["is_china"],
        "china_group": veh["china_group"],
        "china_category": veh["china_category"],
        "powertrain_raw": veh["powertrain_raw"],
        "powertrain": veh["powertrain"],
        "model_raw": veh["handelsbenaming"].replace("", pd.NA),
        "model": pd.NA,
        "units": 1,
        "reg_basis": "new",  # by construction: first admission in period
        "source": SOURCE,
        "vintage": vintage,
    })[list(CANONICAL_COLUMNS)]
    return out.reset_index(drop=True), diag
