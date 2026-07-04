"""Dashboard-facing cross-country views over the canonical tidy table (SPEC §8).

Two deliberately separate measures, so no view ever compares IT's all-powertrain
total against another country's xEV-only total:

1. `china_brand_totals` — **all-powertrain** China-brand units per
   country/period/tier. This is the LIKE-FOR-LIKE cross-country measure: every
   country is summed the same way (all powertrains), so IT (which has no fuel
   dimension, powertrain=unknown) is directly comparable. Use this for §8 view 1.

2. `china_xev_split` — China-brand **xEV** (BEV/PHEV/EREV) per
   country/period/tier/powertrain. Headline-only; `unknown` is excluded, so any
   country whose China rows are entirely `unknown` (IT) drops out. The excluded
   countries are returned for a footnote — never silently mixed in.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from .schema import HEADLINE_XEV, Powertrain

# §4 tiers (cumulative). Order matters for display.
TIERS: dict[str, set[str]] = {
    "T1_brand": {"brand"},
    "T2_brand_rebadge": {"brand", "rebadge"},
    "T3_plus_owned": {"brand", "rebadge", "owned"},
}
_HEADLINE = [p.value for p in HEADLINE_XEV]            # BEV, PHEV, EREV
_UNKNOWN = Powertrain.UNKNOWN.value


def load_processed(processed_dir: str | Path = "data/processed") -> pd.DataFrame:
    """Concatenate every per-country-month canonical table into one frame.

    Prefers parquet; reads registrations_<country>_<period>.parquet only (skips
    the combined registrations.parquet and any view CSVs).
    """
    processed_dir = Path(processed_dir)
    parts = sorted(processed_dir.glob("registrations_??_*.parquet"))
    if not parts:
        raise FileNotFoundError(f"no registrations_<cc>_<period>.parquet under {processed_dir}")
    return pd.concat((pd.read_parquet(p) for p in parts), ignore_index=True)


def china_brand_totals(df: pd.DataFrame, reg_basis: str = "new") -> pd.DataFrame:
    """All-powertrain China-brand units per country/period/tier (includes IT).

    Restricted to `reg_basis` (default 'new') so ES — which also emits used rows —
    is like-for-like with DE/NL/IT (new only).
    """
    df = df[df["reg_basis"] == reg_basis]
    rows = []
    for (country, period), g in df.groupby(["country", "period"], sort=True):
        for tier, cats in TIERS.items():
            rows.append({
                "country": country, "period": period, "tier": tier,
                "measure": "all_powertrain",
                "units": int(g.loc[g["china_category"].isin(cats), "units"].sum()),
            })
    return pd.DataFrame(rows)


def china_brand_by_brand(df: pd.DataFrame, reg_basis: str = "new") -> pd.DataFrame:
    """China-brand units at brand x model_raw x powertrain grain (powers the brand &
    model drill-downs). `powertrain` is `unknown` for IT; `model_raw` is null where the
    source has no model (IT) or is otherwise blank — raw names, not harmonised (§2).
    """
    china = df[(df["reg_basis"] == reg_basis)
               & df["china_category"].isin({"brand", "rebadge", "owned"})]
    keys = ["country", "period", "brand", "china_category", "powertrain", "model_raw"]
    return china.groupby(keys, dropna=False, as_index=False)["units"].sum()


# Sources whose published grand total IS the in-scope passenger market and already
# includes the unattributable residual bucket (KBA INSGESAMT incl. SONSTIGE,
# MIT TOTALE incl. ALTRE). For these we take the FULL reconciled total from the
# backfill ledger. DGT/RDW publish no such passenger grand total, so we use the
# emitted passenger sum (DGT TURISMO / RDW Personenauto have no residual bucket).
_FULL_TOTAL_SOURCES = {"kba", "mit"}


def market_totals(df: pd.DataFrame, ledger_path: str | Path | None = None,
                  reg_basis: str = "new") -> pd.DataFrame:
    """Per country/period total passenger-car registrations — the share denominator.

    The **full reconciled market total**, including the SONSTIGE (DE) / ALTRE (IT)
    residual of unattributable small brands. DE's SONSTIGE is dropped from the
    emitted canonical rows, so for KBA/MIT we read the reconciled grand total from
    the backfill ledger; ES/NL have no residual, so the emitted passenger sum is the
    full total. The China numerator (china_brand_* views) stays named-brand only.
    """
    base = (df[df["reg_basis"] == reg_basis]
            .groupby(["country", "period"], as_index=False)
            .agg(total_market_units=("units", "sum"), source=("source", "first")))
    if ledger_path and Path(ledger_path).exists():
        led = pd.read_csv(ledger_path)
        led = led[led["status"] == "ok"][["country", "period", "source_total"]]
        base = base.merge(led, on=["country", "period"], how="left")
        use = base["source"].isin(_FULL_TOTAL_SOURCES) & base["source_total"].notna()
        base.loc[use, "total_market_units"] = base.loc[use, "source_total"].astype(int)
    return base[["country", "period", "total_market_units"]]


def china_xev_split(df: pd.DataFrame, reg_basis: str = "new") -> tuple[pd.DataFrame, list[str]]:
    """China-brand xEV split per country/period/tier/powertrain (excludes unknown).

    Returns (long_df, excluded_countries). `excluded_countries` are those with any
    `unknown`-powertrain China rows (e.g. IT) — surface as a footnote.
    """
    df = df[df["reg_basis"] == reg_basis]
    china = df[df["china_category"].isin({"brand", "rebadge", "owned"})]
    excluded = sorted(china.loc[china["powertrain"] == _UNKNOWN, "country"].unique())
    headline = china[china["powertrain"].isin(_HEADLINE)]
    rows = []
    for (country, period), g in headline.groupby(["country", "period"], sort=True):
        for tier, cats in TIERS.items():
            gt = g[g["china_category"].isin(cats)]
            for pt in _HEADLINE:
                rows.append({
                    "country": country, "period": period, "tier": tier,
                    "powertrain": pt, "measure": "xev",
                    "units": int(gt.loc[gt["powertrain"] == pt, "units"].sum()),
                })
    split = pd.DataFrame(rows)
    # Guarantee: the xEV split never contains unknown or an excluded country.
    assert _UNKNOWN not in set(split.get("powertrain", []))
    assert not set(split.get("country", [])) & set(excluded)
    return split, excluded


def write_views(df: pd.DataFrame, out_dir: str | Path = "data/processed") -> dict:
    """Write the combined table + both view CSVs. Returns paths + footnote info."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    totals = china_brand_totals(df)
    split, excluded = china_xev_split(df)

    combined = out_dir / "registrations.parquet"
    df.to_parquet(combined, index=False)
    totals_csv = out_dir / "view_china_brand_totals.csv"
    totals.to_csv(totals_csv, index=False)
    split_csv = out_dir / "view_china_xev_split.csv"
    split.to_csv(split_csv, index=False)
    by_brand_csv = out_dir / "view_china_brand_totals_by_brand.csv"
    china_brand_by_brand(df).to_csv(by_brand_csv, index=False)
    market_csv = out_dir / "market_totals.csv"
    market_totals(df, ledger_path=out_dir / "_backfill_ledger.csv").to_csv(market_csv, index=False)
    # footnote travels with the xEV view so the omission is never silent
    note = (f"# xEV split excludes {excluded or 'none'} "
            f"(no fuel dimension -> powertrain=unknown). Use view_china_brand_totals.csv "
            f"for like-for-like all-powertrain cross-country comparison.\n")
    (out_dir / "view_china_xev_split.README.md").write_text(note, encoding="utf-8")
    return {"combined": combined, "totals": totals_csv, "split": split_csv, "excluded": excluded}
