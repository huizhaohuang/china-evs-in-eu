"""Spain vertical slice (SPEC §10 step 2): one month, end to end + one chart.

Run from repo root:  python scripts/build_es_slice.py

Loads the local DGT zip -> canonical rows -> tidy table -> validates -> writes
data/processed/registrations_es_2026-04.{parquet,csv} and one chart of
Chinese-BRAND xEV (BEV+PHEV+EREV) registrations. Prints the diagnostic report.
"""
from __future__ import annotations

import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src import pipeline  # noqa: E402
from src.schema import HEADLINE_XEV  # noqa: E402

PERIOD = "2026-04"
VINTAGE = "2026-06-15"
ZIP = ROOT / "data/raw/dgt/2026-04/export_mensual_mat_202604.zip"
OUT = ROOT / "data/processed"
HEADLINE = [p.value for p in HEADLINE_XEV]  # BEV, PHEV, EREV


# Three transparent headline tiers (SPEC §4). Nested/cumulative.
TIERS = [
    ("T1", "brand", {"brand"}),
    ("T2", "brand+rebadge", {"brand", "rebadge"}),
    ("T3", "+owned", {"brand", "rebadge", "owned"}),
]


def _split(df: pd.DataFrame) -> pd.Series:
    return df.groupby("powertrain")["units"].sum().reindex(HEADLINE, fill_value=0).astype(int)


def main() -> None:
    res = pipeline.run("ES", PERIOD, ZIP, vintage=VINTAGE, out_dir=OUT)
    tidy, diag = res["tidy"], res["diagnostics"]

    # Headline universe: new registrations, xEV only (BEV+PHEV+EREV; HEV excluded).
    xev = tidy[(tidy["reg_basis"] == "new") & (tidy["powertrain"].isin(HEADLINE))]
    splits = {code: _split(xev[xev["china_category"].isin(cats)]) for code, _, cats in TIERS}
    totals = {code: int(splits[code].sum()) for code, _, _ in TIERS}

    # ---- chart: three nested tiers, stacked by powertrain ----
    colors = {"BEV": "#1b7837", "PHEV": "#7fbf7b", "EREV": "#d9f0d3"}
    labels = [f"{code}\n{name}" for code, name, _ in TIERS]
    fig, ax = plt.subplots(figsize=(8, 6))
    bottom = [0, 0, 0]
    for pt in HEADLINE:
        vals = [int(splits[code][pt]) for code, _, _ in TIERS]
        ax.bar(labels, vals, bottom=bottom, label=pt, color=colors[pt])
        bottom = [b + v for b, v in zip(bottom, vals)]
    for i, (code, _, _) in enumerate(TIERS):
        ax.text(i, totals[code] + max(totals.values()) * 0.01, f"{totals[code]:,}",
                ha="center", va="bottom", fontweight="bold")
    ax.set_ylabel("New passenger-car registrations (units)")
    ax.set_title(f"Chinese xEV registrations in Spain — {PERIOD}\n"
                 f"three headline tiers (§4), new regs, BEV+PHEV+EREV (source: DGT)")
    ax.legend(title="powertrain", loc="upper left")
    fig.tight_layout()
    chart = OUT / f"es_{PERIOD}_china_xev_tiers.png"
    fig.savefig(chart, dpi=130)

    # ---------------------------- report ----------------------------
    print("=" * 72)
    print(f"SPAIN SLICE — DGT {PERIOD}  (vintage {VINTAGE})")
    print("=" * 72)
    print(f"raw vehicle rows in file ....... {diag.total_data_rows:,}")
    print(f"  passenger cars (TURISMO) ..... {diag.passenger_rows:,}")
    print(f"  skipped (non-714 / header) ... {diag.skipped_bad_width}")
    print(f"  dropped, FEC out of {PERIOD} .. {diag.out_of_period_rows}")
    print(f"tidy fact rows written ......... {len(tidy):,}")
    print(f"china-linked passenger rows .... {diag.china_rows:,}")
    print(f"outputs ........................ {[p.name for p in res['paths'].values()]}, {chart.name}")

    print("\n-- Three headline tiers (new regs, xEV = BEV+PHEV+EREV) --")
    for code, name, _ in TIERS:
        s = splits[code]
        extra = "  [reference only]" if code == "T3" else ""
        print(f"   {code} {name:13s} = {totals[code]:>5,} xEV   "
              f"(BEV {s['BEV']:>4}, PHEV {s['PHEV']:>4}, EREV {s['EREV']:>3}){extra}")
    print(f"   rebadge increment (T2-T1) ... +{totals['T2'] - totals['T1']:,}")
    print(f"   owned increment   (T3-T2) ... +{totals['T3'] - totals['T2']:,}")

    print("\n-- Brands in 'rebadge' (xEV new units; total all-powertrain) --")
    reb = tidy[tidy["china_category"] == "rebadge"]
    reb_xev = xev[xev["china_category"] == "rebadge"].groupby("brand")["units"].sum()
    for brand in sorted(reb["brand"].unique()):
        rows = reb[reb["brand"] == brand]
        grp = rows["china_group"].iloc[0]
        print(f"   {brand:12s} group={grp:15s} xEV(new)={int(reb_xev.get(brand, 0)):>4}   "
              f"total={int(rows['units'].sum()):>4}")

    print("\n-- is_china rows by category x powertrain (units, ALL reg_basis) --")
    ic = tidy[tidy["is_china"]]
    tab = ic.pivot_table(index=["china_category", "brand"], columns="powertrain",
                         values="units", aggfunc="sum", fill_value=0, sort=False)
    tab["TOTAL"] = tab.sum(axis=1)
    tab = tab.sort_values(["china_category", "TOTAL"], ascending=[True, False])
    with pd.option_context("display.max_rows", None, "display.width", 160):
        print(tab)

    print("\n-- powertrain mapping coverage --")
    if diag.unmapped_powertrain:
        print(f"   UNMAPPED powertrain_raw -> fell back to 'other': {diag.unmapped_powertrain}")
    else:
        print("   every powertrain_raw token resolved via ref/powertrain_map.csv")


if __name__ == "__main__":
    main()
