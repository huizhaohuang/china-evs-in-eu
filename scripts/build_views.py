"""Build the §8 cross-country views from all processed country-months.

Run from repo root:  python scripts/build_views.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src import views  # noqa: E402

OUT = ROOT / "data/processed"


def main() -> None:
    df = views.load_processed(OUT)
    res = views.write_views(df, OUT)
    totals = views.china_brand_totals(df)
    split, excluded = views.china_xev_split(df)

    print("=" * 70)
    print("CROSS-COUNTRY VIEWS (§8)")
    print("=" * 70)
    print(f"country-months in processed: {df[['country','period']].drop_duplicates().shape[0]}")
    print(f"\n-- China-brand ALL-POWERTRAIN totals (like-for-like, includes IT) --")
    piv = totals.pivot_table(index=["country", "period"], columns="tier",
                             values="units", fill_value=0)
    print(piv.to_string())
    print(f"\n-- China-brand xEV split (tier T1_brand): countries = {sorted(split['country'].unique())} --")
    print(f"   EXCLUDED from xEV (powertrain=unknown): {excluded or 'none'}")
    # tiers are cumulative — show one tier (T1) per powertrain, never sum across tiers
    xpiv = (split[split["tier"] == "T1_brand"]
            .pivot_table(index=["country", "period"], columns="powertrain",
                         values="units", fill_value=0))
    print(xpiv.to_string())
    bb = pd.read_csv(OUT / "view_china_brand_totals_by_brand.csv") \
        if (OUT / "view_china_brand_totals_by_brand.csv").exists() else None
    if bb is not None:
        print(f"\n-- brand-level export: {len(bb)} rows, {bb['brand'].nunique()} brands "
              "(powers brand & model drill-downs) --")
    print(f"outputs: {[Path(p).name for k, p in res.items() if k != 'excluded']} "
          "+ view_china_brand_totals_by_brand.csv, market_totals.csv")


if __name__ == "__main__":
    main()
