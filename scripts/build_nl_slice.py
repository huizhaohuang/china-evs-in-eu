"""Netherlands vertical slice (SPEC §10): one month, end to end + three tiers.

Reads the fetched RDW JSON (run scripts/fetch_rdw.py 2026-04 first), builds the
canonical tidy table, validates it, writes parquet+csv, draws the three-tier
chart, and prints the NL diagnostic report.

Run from repo root:  python scripts/build_nl_slice.py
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
RAW = ROOT / "data/raw/rdw" / PERIOD
OUT = ROOT / "data/processed"
HEADLINE = [p.value for p in HEADLINE_XEV]  # BEV, PHEV, EREV

TIERS = [
    ("T1", "brand", {"brand"}),
    ("T2", "brand+rebadge", {"brand", "rebadge"}),
    ("T3", "+owned", {"brand", "rebadge", "owned"}),
]


def _split(df: pd.DataFrame) -> pd.Series:
    return df.groupby("powertrain")["units"].sum().reindex(HEADLINE, fill_value=0).astype(int)


def main() -> None:
    res = pipeline.run("NL", PERIOD, RAW, vintage=VINTAGE, out_dir=OUT)
    tidy, diag = res["tidy"], res["diagnostics"]

    xev = tidy[(tidy["reg_basis"] == "new") & (tidy["powertrain"].isin(HEADLINE))]
    splits = {c: _split(xev[xev["china_category"].isin(cats)]) for c, _, cats in TIERS}
    totals = {c: int(splits[c].sum()) for c, _, _ in TIERS}

    # ---- chart: three nested tiers, stacked by powertrain ----
    colors = {"BEV": "#1b7837", "PHEV": "#7fbf7b", "EREV": "#d9f0d3"}
    labels = [f"{c}\n{name}" for c, name, _ in TIERS]
    fig, ax = plt.subplots(figsize=(8, 6))
    bottom = [0, 0, 0]
    for pt in HEADLINE:
        vals = [int(splits[c][pt]) for c, _, _ in TIERS]
        ax.bar(labels, vals, bottom=bottom, label=pt, color=colors[pt])
        bottom = [b + v for b, v in zip(bottom, vals)]
    for i, (c, _, _) in enumerate(TIERS):
        ax.text(i, totals[c] + max(totals.values()) * 0.01, f"{totals[c]:,}",
                ha="center", va="bottom", fontweight="bold")
    ax.set_ylabel("New passenger-car registrations (units)")
    ax.set_title(f"Chinese xEV registrations in the Netherlands — {PERIOD}\n"
                 f"three headline tiers (§4), new regs, BEV+PHEV+EREV (source: RDW)")
    ax.legend(title="powertrain", loc="upper left")
    fig.tight_layout()
    chart = OUT / f"nl_{PERIOD}_china_xev_tiers.png"
    fig.savefig(chart, dpi=130)

    # ---------------------------- report ----------------------------
    print("=" * 72)
    print(f"NETHERLANDS SLICE — RDW {PERIOD}  (vintage {VINTAGE})")
    print("=" * 72)
    print("new-registration rule: voertuigsoort=Personenauto AND "
          "datum_eerste_toelating in month")
    print(f"  raw vehicle rows fetched ....... {diag.total_vehicle_rows:,}")
    print(f"  motorhomes (kampeerwagen) drop . {diag.kampeerwagen_excluded}")
    print(f"  out-of-period dropped .......... {diag.out_of_period_rows}")
    print(f"  -> new passenger cars (loaded) . {diag.passenger_rows:,}  (all reg_basis=new)")
    print(f"  imported-used EXCLUDED (report). {diag.imported_used_excluded:,}  "
          f"(registered in NL {PERIOD} but first-admitted earlier)")
    print(f"tidy fact rows written ......... {len(tidy):,}")
    print(f"china-linked rows .............. {diag.china_rows:,}")
    print(f"outputs ........................ {[p.name for p in res['paths'].values()]}, {chart.name}")

    print("\n-- Three headline tiers (new regs, xEV = BEV+PHEV+EREV) --")
    for c, name, _ in TIERS:
        s = splits[c]
        extra = "  [reference only]" if c == "T3" else ""
        print(f"   {c} {name:13s} = {totals[c]:>5,} xEV   "
              f"(BEV {s['BEV']:>4}, PHEV {s['PHEV']:>4}, EREV {s['EREV']:>3}){extra}")
    print(f"   rebadge increment (T2-T1) ... +{totals['T2'] - totals['T1']:,}  "
          f"(no rebadge marques present in NL this month)")
    print(f"   owned increment   (T3-T2) ... +{totals['T3'] - totals['T2']:,}")
    print("   NOTE: EREV == 0 by construction — RDW has no range-extender class, "
          "so EREVs fold into PHEV (OVC-HEV).")

    print("\n-- is_china rows by category x powertrain (units) --")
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

    print(f"\n-- Merk not in the China allow-list ({len(diag.unmapped_merk)} distinct "
          "-> treated as non-China) --")
    print("   (sanity: none of these should be a Chinese marque)")
    items = sorted(diag.unmapped_merk.items(), key=lambda kv: -kv[1])
    print("   " + ", ".join(f"{m}({c})" for m, c in items))


if __name__ == "__main__":
    main()
