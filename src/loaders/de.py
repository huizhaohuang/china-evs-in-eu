"""DE loader: KBA FZ 10.1 monthly Neuzulassungen -> canonical Registration rows.

Source: Kraftfahrt-Bundesamt (id `kba`), table FZ 10.1 "Neuzulassungen von
Personenkraftwagen nach Marken und Modellreihen". Downloaded XLSX (German,
multi-row headers, umlauts) under data/raw/kba/<period>/; this loader transforms
it offline. Unlike ES/NL this source is **already aggregated** by Marke ×
Modellreihe × Kraftstoffart, so a row's `units` is a count, not 1.

DE-specific decisions (re-verified per SPEC §5 — do NOT clone ES/NL):

1. **All rows are new.** FZ 10.1 is Neuzulassungen (new registrations). Used
   transactions (Besitzumschreibungen) are a different KBA series and out of
   scope, so every emitted row is `reg_basis="new"`.

2. **Powertrain from KBA's Kraftstoffart columns** (month value of each group):
     - "mit Elektroantrieb (BEV)"        -> BEV
     - "Plug-in-Hybridantrieb"           -> PHEV
     - "Hybridantrieb (ohne Plug-in)"    -> HEV
     - residual (Insgesamt - the above)  -> other  (petrol/diesel/gas/H2; KBA has
       no Benzin column, so "other" is computed and reconciles to the total)
   **Range-extenders / EREV: KBA counts them as Plug-in-Hybrid** (per the KBA
   glossary: REx EVs "are not shown separately... counted as Plug-in-Hybrids based
   on their two energy converters and external charging capability"). FZ 10.1 has
   no range-extender column, so EREV cannot be isolated and folds into PHEV
   (expect EREV == 0). This mirrors NL and satisfies the SPEC §2 EREV rule.

3. **Holder split (private vs gewerblich)**: NOT available here. FZ 10.1 has no
   holder columns; KBA publishes the private/commercial split only in aggregate
   (market-level), not by brand/month. We therefore record `reg_basis="new"` for
   all rows and DO NOT net out self-registrations (Eigenzulassungen) — KBA exposes
   no clean self-registration flag. See Diagnostics.holder_split_available.

Row structure: a brand's first model row carries the Marke in col B; continuation
model rows leave col B blank; "<MARKE> ZUSAMMEN" (col C blank) are brand subtotals
and "NEUZULASSUNGEN INSGESAMT" the grand total — both skipped. "SONSTIGE ZUSAMMEN"
(misc small brands, not attributable to a Marke) is reported and excluded.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import openpyxl
import pandas as pd

from ..normalize import (
    BrandRule,
    load_brands,
    load_powertrain_map,
    normalize_brand,
    normalize_powertrain,
)
from ..schema import CANONICAL_COLUMNS

SOURCE = "kba"
COUNTRY = "DE"
SHEET_ALIASES = ("FZ 10.1", "FZ10.1")  # KBA dropped the space in 2021-2023 files
# KBA rounds/suppresses small counts ("Aufgrund von Rundungen können die Gesamtwerte
# von der Summe der einzelnen Werte abweichen"), so the parsed total can differ from
# INSGESAMT by a hair. Allow that tiny gap; anything larger fails reconciliation.
RECONCILE_REL_TOL = 0.002  # 0.2% of INSGESAMT

# KBA Kraftstoffart label -> the token resolved via ref/powertrain_map.csv.
PT_BEV = "Elektro (BEV)"
PT_PHEV = "Plug-in-Hybrid"
PT_HEV = "Hybrid (ohne Plug-in)"
PT_OTHER = "andere"


@dataclass
class Diagnostics:
    period: str
    distinct_marke: int = 0
    model_rows: int = 0
    emitted_rows: int = 0
    grand_total: int = 0
    reconciled: bool = False
    reconcile_diff: int = 0            # |parsed+sonstige - INSGESAMT| (KBA rounding)
    header_row: int = 0               # 1-based, for transparency (it drifts)
    sonstige_excluded_units: int = 0
    suppressed_cells: int = 0          # '.', '/', '()' in powertrain/total cells
    holder_split_available: bool = False
    unmapped_powertrain: dict = field(default_factory=dict)
    unmapped_marke: dict = field(default_factory=dict)
    china_rows: int = 0


def _num(v) -> int:
    """KBA cell -> int. '-' is none/zero; '.', '/', '()' are suppressed (-> 0)."""
    if isinstance(v, (int, float)):
        return int(v)
    return 0


def _is_suppressed(v) -> bool:
    return isinstance(v, str) and v.strip() not in ("", "-")


def _norm(v) -> str:
    """Collapse whitespace/newlines so wrapped German labels compare cleanly."""
    return re.sub(r"\s+", " ", str(v)).strip() if v is not None else ""


@dataclass
class _Cols:
    """0-based column indices, detected by label (robust to position drift)."""
    header_row: int
    marke: int
    modell: int
    total: int
    hev: int
    phev: int
    bev: int


def _detect(grid: list[tuple]) -> _Cols:
    """Locate the header row + powertrain columns by German label, not position.

    Handles the 2021-2024 drift: header-row offset and line-wrapped group labels.
    """
    hr = next((i for i, r in enumerate(grid)
               if any(_norm(c) == "Marke" for c in r)
               and any(_norm(c) == "Modellreihe" for c in r)), None)
    if hr is None:
        raise ValueError("no header row with 'Marke' and 'Modellreihe'")
    head = [_norm(c) for c in grid[hr]]
    grp = [_norm(c) for c in grid[hr - 1]]  # group-label row (merged, label at 1st col)

    def in_head(label):
        return next((i for i, c in enumerate(head) if c == label), None)

    def in_grp(pred):
        return next((i for i, c in enumerate(grp) if pred(c)), None)

    cols = {
        "marke": in_head("Marke"),
        "modell": in_head("Modellreihe"),
        "total": in_grp(lambda c: c == "Insgesamt"),
        # aggregate columns only — exclude the Benzin-/Diesel- split variants
        "hev": in_grp(lambda c: c.startswith("Hybridantrieb (ohne Plug-in")),
        "phev": in_grp(lambda c: c == "Plug-in-Hybridantrieb"),
        "bev": in_grp(lambda c: "Elektroantrieb (BEV)" in c),
    }
    missing = [k for k, v in cols.items() if v is None]
    if missing:
        raise ValueError(f"could not detect columns {missing} (header row {hr + 1})")
    return _Cols(hr, **cols)


def load(
    xlsx_path: str | Path,
    *,
    period: str,
    vintage: str,
    brands_csv: str | Path = "ref/brands.csv",
    powertrain_csv: str | Path = "ref/powertrain_map.csv",
) -> tuple[pd.DataFrame, Diagnostics]:
    """Transform one month of KBA FZ 10.1 into per-(brand, model, powertrain) rows."""
    rules: list[BrandRule] = load_brands(brands_csv)
    pmap = load_powertrain_map(powertrain_csv)
    diag = Diagnostics(period=period)

    wb = openpyxl.load_workbook(xlsx_path, read_only=True, data_only=True)
    sheet = next((s for s in SHEET_ALIASES if s in wb.sheetnames), None)
    if sheet is None:
        raise ValueError(f"no FZ 10.1 sheet (have {wb.sheetnames}) in {xlsx_path}")
    ws = wb[sheet]
    # read_only sheets don't support random cell access well; pull rows into a list.
    grid = [tuple(r) for r in ws.iter_rows(values_only=True)]
    cols = _detect(grid)
    diag.header_row = cols.header_row + 1

    rows_out: list[dict] = []
    seen_marke: set[str] = set()
    current_marke: str | None = None

    for raw in grid[cols.header_row + 1:]:
        c2 = str(raw[cols.marke]).strip() if raw[cols.marke] else ""
        c3 = str(raw[cols.modell]).strip() if raw[cols.modell] else ""

        if c2 and not c3:  # subtotal / grand total / footer / Hinweis note
            up = c2.upper()
            tot = _num(raw[cols.total])
            # EXACT label + numeric total — so prose notes that merely mention
            # "INSGESAMT"/"SONSTIGE" (with a blank total) can't zero the real value.
            if up in ("NEUZULASSUNGEN INSGESAMT", "INSGESAMT") and tot:
                diag.grand_total = tot
            elif up in ("SONSTIGE", "SONSTIGE ZUSAMMEN") and tot:
                diag.sonstige_excluded_units = tot
            continue
        if not c3:
            continue
        if c2:  # first model row of a brand
            current_marke = c2
        if current_marke is None:
            continue

        seen_marke.add(current_marke)
        diag.model_rows += 1
        total = _num(raw[cols.total])
        bev, phev, hev = _num(raw[cols.bev]), _num(raw[cols.phev]), _num(raw[cols.hev])
        for v in (raw[cols.total], raw[cols.bev], raw[cols.phev], raw[cols.hev]):
            if _is_suppressed(v):
                diag.suppressed_cells += 1
        buckets = [(PT_BEV, bev), (PT_PHEV, phev), (PT_HEV, hev), (PT_OTHER, total - bev - phev - hev)]
        for token, units in buckets:
            if units <= 0:
                continue
            rows_out.append({"marke": current_marke, "modell": c3,
                             "powertrain_raw": token, "units": units})

    diag.distinct_marke = len(seen_marke)
    df = pd.DataFrame(rows_out)

    # --- powertrain ---
    pt_map = {}
    for token in df["powertrain_raw"].unique():
        pt_map[token] = normalize_powertrain(COUNTRY, token, pmap).value
        if (COUNTRY, token.strip().lower()) not in pmap:
            diag.unmapped_powertrain[token] = int(df.loc[df["powertrain_raw"] == token, "units"].sum())
    df["powertrain"] = df["powertrain_raw"].map(pt_map)

    # --- brand (resolve on unique Marke) ---
    binfo = {m: normalize_brand(m, rules) for m in df["marke"].unique()}
    for m, info in binfo.items():
        if not info.is_china:
            diag.unmapped_marke[m] = int(df.loc[df["marke"] == m, "units"].sum())
    df["brand"] = df["marke"].map(lambda m: binfo[m].brand)
    df["is_china"] = df["marke"].map(lambda m: binfo[m].is_china)
    df["china_group"] = df["marke"].map(lambda m: binfo[m].group)
    df["china_category"] = df["marke"].map(
        lambda m: binfo[m].china_category.value if binfo[m].china_category else None)
    diag.china_rows = int(df.loc[df["is_china"], "units"].sum())
    diag.emitted_rows = len(df)
    diag.reconcile_diff = abs(int(df["units"].sum()) + diag.sonstige_excluded_units - diag.grand_total)
    tol = max(1, round(RECONCILE_REL_TOL * diag.grand_total))
    diag.reconciled = bool(diag.grand_total) and diag.reconcile_diff <= tol

    out = pd.DataFrame({
        "country": COUNTRY,
        "period": period,
        "brand_raw": df["marke"],
        "brand": df["brand"],
        "is_china": df["is_china"],
        "china_group": df["china_group"],
        "china_category": df["china_category"],
        "powertrain_raw": df["powertrain_raw"],
        "powertrain": df["powertrain"],
        "model_raw": df["modell"],
        "model": pd.NA,                # harmonisation deferred (KBA gives clean Modellreihe)
        "units": df["units"],
        "reg_basis": "new",            # FZ 10.1 = Neuzulassungen, by definition
        "source": SOURCE,
        "vintage": vintage,
    })[list(CANONICAL_COLUMNS)]
    return out.reset_index(drop=True), diag
