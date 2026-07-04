"""IT loader: MIT monthly immatricolazioni -> brand-level rows (SPEC §5).

Source: Ministero delle Infrastrutture e dei Trasporti (id `mit`), "Mercato del
Nuovo" monthly bulletin PDF ("Nuovo <Mese> <Anno>.pdf"). Government source, NOT
UNRAE/ANFIA (§5). Downloaded into data/raw/mit/<period>/; parsed offline with
pdfplumber.

** Powertrain = UNKNOWN (SPEC §5 decision) **
MIT's monthly public release is **brand totals only** — it has NO powertrain /
`alimentazione` dimension (the fuel breakdown exists only as ANFIA/UNRAE
*elaborations*, which §5 forbids as the published source). Rather than fabricate a
powertrain (forcing every IT row to `other` would erase BYD's BEVs), every IT row
is emitted with `powertrain = unknown` / `powertrain_raw = "n/d"`. UNKNOWN counts
in brand/country/share/tier views but is excluded from powertrain-split aggregates
(aggregate.powertrain_split). Range-extender coding cannot be resolved from MIT;
the intended IT taxonomy incl. REx->PHEV is recorded prospectively in
ref/powertrain_map.csv for when/if a fuel-bearing source is wired.

What IT delivers from MIT: brand-level new-registration totals, reconciled to MIT's
stated grand total, classified into the three §4 tiers (so the rebadge weight
T2-T1 is visible — DR/EVO etc.).

Other notes:
  * These are immatricolazioni = new registrations; used (passaggi di proprietà)
    is a separate file, out of scope -> reg_basis="new".
  * Italian thousands separator is ".", so "1.789" = 1789, "150.096" = 150096.
  * MIT lists ~38 marche individually and lumps the long tail into "ALTRE", which
    is unattributable to a brand (may hide small Chinese marques) -> reported.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd
import pdfplumber

from ..normalize import BrandRule, load_brands, normalize_brand
from ..schema import CANONICAL_COLUMNS, Powertrain

SOURCE = "mit"
COUNTRY = "IT"
ALTRE = "ALTRE"
TOTALE = "TOTALE"
POWERTRAIN_RAW = "n/d"  # MIT publishes no alimentazione -> powertrain UNKNOWN

# An integer with Italian thousands dots: 837, 1.789, 150.096 (NOT 1.19 share).
_COUNT_RE = re.compile(r"^\d{1,3}(?:\.\d{3})*$")


@dataclass
class Diagnostics:
    period: str
    n_marche: int = 0
    parsed_total: int = 0
    stated_total: int = 0
    reconciled: bool = False
    altre_units: int = 0           # unattributable long tail
    china_units: int = 0
    powertrain_available: bool = False   # MIT provides none
    unmapped_marche: dict = field(default_factory=dict)


def parse_amount(s: str) -> int:
    """Italian integer -> int ('1.789' -> 1789). '.' is the thousands separator."""
    return int(s.replace(".", ""))


def extract_marca_units(line: str) -> tuple[str, int] | None:
    """From a bulletin row, return (marca, units) using the first count token.

    The MAGGIO-month count is the first integer-with-thousands token; the brand
    name is everything before it. Percentage tokens like '1.19' don't match.
    """
    tokens = line.split()
    for i, tok in enumerate(tokens):
        if i > 0 and _COUNT_RE.match(tok):
            name = " ".join(tokens[:i]).strip()
            if name:
                return name, parse_amount(tok)
            return None
    return None


def rows_from_lines(lines: list[str]) -> tuple[list[tuple[str, int]], int]:
    """Pure parser: bulletin text lines -> ([(marca, units), ...], stated_total).

    Rows run from the 'MARCHE' header to the 'TOTALE' line; TOTALE is returned
    separately as the stated grand total (for reconciliation), ALTRE is kept.
    """
    rows: list[tuple[str, int]] = []
    stated_total = 0
    started = False
    for line in lines:
        if line.strip().startswith("MARCHE"):
            started = True
            continue
        if not started:
            continue
        parsed = extract_marca_units(line)
        if not parsed:
            continue
        name, units = parsed
        if name.upper() == TOTALE:
            stated_total = units
            break
        rows.append((name, units))
    return rows, stated_total


def parse_brand_totals(pdf_path: str | Path) -> tuple[list[tuple[str, int]], int]:
    """Open the 'Nuovo' bulletin PDF and parse its brand-totals table."""
    with pdfplumber.open(pdf_path) as pdf:
        lines = (pdf.pages[0].extract_text() or "").splitlines()
    return rows_from_lines(lines)


def build_rows(
    rows: list[tuple[str, int]],
    stated_total: int,
    *,
    period: str,
    vintage: str,
    rules: list[BrandRule],
) -> tuple[pd.DataFrame, Diagnostics]:
    """Classify (marca, units) rows into canonical rows (powertrain=UNKNOWN)."""
    diag = Diagnostics(period=period, stated_total=stated_total)
    recs = []
    for marca, units in rows:
        if marca.upper() == ALTRE:
            diag.altre_units = units
        info = normalize_brand(marca, rules)
        if not info.is_china:
            diag.unmapped_marche[marca] = units
        recs.append({
            "country": COUNTRY, "period": period,
            "brand_raw": marca, "brand": info.brand, "is_china": info.is_china,
            "china_group": info.group,
            "china_category": info.china_category.value if info.china_category else None,
            "powertrain_raw": POWERTRAIN_RAW,        # MIT supplies no fuel field
            "powertrain": Powertrain.UNKNOWN.value,  # SPEC §5 decision
            "model_raw": pd.NA,                      # bulletin is brand-level
            "model": pd.NA,
            "units": units, "reg_basis": "new", "source": SOURCE, "vintage": vintage,
        })

    df = pd.DataFrame(recs, columns=list(CANONICAL_COLUMNS))
    diag.n_marche = len(df)
    diag.parsed_total = int(df["units"].sum())
    diag.reconciled = bool(stated_total and diag.parsed_total == stated_total)
    diag.china_units = int(df.loc[df["is_china"], "units"].sum())
    return df, diag


def load(
    pdf_path: str | Path,
    *,
    period: str,
    vintage: str,
    brands_csv: str | Path = "ref/brands.csv",
) -> tuple[pd.DataFrame, Diagnostics]:
    """Parse one month of MIT brand totals into canonical rows (powertrain=UNKNOWN)."""
    rules: list[BrandRule] = load_brands(brands_csv)
    rows, stated_total = parse_brand_totals(pdf_path)
    return build_rows(rows, stated_total, period=period, vintage=vintage, rules=rules)
