"""Aggregate per-vehicle canonical rows -> monthly tidy fact table (SPEC §3/§9).

Collapses the loader's per-vehicle rows (units=1) to one tidy row per
(country, period, brand_raw, brand, powertrain_raw, powertrain, reg_basis, ...)
with units summed. Model harmonisation is deferred, so the grain stays at brand x
powertrain and model_raw/model are null here (best-effort overlay, SPEC §2).

Raw fields (brand_raw, powertrain_raw) are kept in the grain so provenance and
totals reconcile — e.g. brand "MG" may arrive as both "MG" and "MG ROEWE".
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from .schema import CANONICAL_COLUMNS, Powertrain, Registration

# Grain = everything except the measure and the (deferred) harmonised model. We KEEP
# `model_raw` (raw model names) so the fact table matches SPEC §3's
# (country, month, brand, powertrain, [model]) grain and can power model drill-downs.
GROUP_KEYS = [c for c in CANONICAL_COLUMNS if c not in ("units", "model")]

UNKNOWN = Powertrain.UNKNOWN.value


def aggregate(df: pd.DataFrame) -> pd.DataFrame:
    """Sum units over the brand x model_raw x powertrain grain (CANONICAL_COLUMNS order)."""
    g = df.groupby(GROUP_KEYS, dropna=False, as_index=False)["units"].sum()
    g["model"] = pd.NA  # harmonised model deferred (SPEC §2); raw model names kept
    g = g.sort_values(["country", "period", "is_china", "units"], ascending=[True, True, False, False])
    return g[list(CANONICAL_COLUMNS)].reset_index(drop=True)


def powertrain_split(
    df: pd.DataFrame, by: list[str] | None = None, value: str = "units"
) -> tuple[pd.DataFrame, int]:
    """Aggregate by powertrain, EXCLUDING `unknown` (SPEC §5 rule).

    `unknown` rows (sources with no fuel dimension, e.g. IT/MIT) must never appear
    in a powertrain-split result — they'd masquerade as a powertrain. They still
    count in brand/country/share/tier views, which don't call this.

    Returns (result, excluded_units) where excluded_units is the `unknown` total
    dropped — surface it as a footnote so the omission is never silent.
    """
    excluded = int(df.loc[df["powertrain"] == UNKNOWN, value].sum())
    known = df[df["powertrain"] != UNKNOWN]
    cols = (by or []) + ["powertrain"]
    result = known.groupby(cols, dropna=False, as_index=False)[value].sum()
    return result, excluded


def _none_if_na(v):
    """pandas/Arrow NA -> None so Optional fields validate under pydantic v1."""
    if v is None:
        return None
    try:
        return None if pd.isna(v) else v
    except (TypeError, ValueError):
        return v


def validate_frame(df: pd.DataFrame) -> list[Registration]:
    """Validate every row against the canonical schema. Raises on the first bad row."""
    records = df.to_dict(orient="records")
    return [Registration(**{k: _none_if_na(v) for k, v in r.items()}) for r in records]


def write_outputs(df: pd.DataFrame, out_dir: str | Path, stem: str) -> dict[str, Path]:
    """Write the tidy table as parquet (canonical) + csv mirror (dashboard)."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    parquet = out_dir / f"{stem}.parquet"
    csv = out_dir / f"{stem}.csv"
    df.to_parquet(parquet, index=False)
    df.to_csv(csv, index=False)
    return {"parquet": parquet, "csv": csv}
