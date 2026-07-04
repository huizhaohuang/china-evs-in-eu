"""Germany vertical slice (SPEC §10): one month, end to end + three tiers.

Reads the local KBA FZ 10.1 xlsx (download it into data/raw/kba/2026-04/ first),
builds the canonical tidy table, validates it, writes parquet+csv, draws the
three-tier chart, and prints the DE diagnostic report.

Run from repo root:  python scripts/build_de_slice.py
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
XLSX = ROOT / "data/raw/kba" / PERIOD / "fz10_2026_04.xlsx"
OUT = ROOT / "data/processed"
HEADLINE = [p.value for p in HEADLINE_XEV]

TIERS = [
    ("T1", "brand", {"brand"}),
    ("T2", "brand+rebadge", {"brand", "rebadge"}),
    ("T3", "+owned", {"brand", "rebadge", "owned"}),
]


def _split(df: pd.DataFrame) -> pd.Series:
    return df.groupby("powertrain")["units"].sum().reindex(HEADLINE, fill_value=0).astype(int)


def main() -> None:
    res = pipeline.run("DE", PERIOD, XLSX, vintage=VINTAGE, out_dir=OUT)
    tidy, diag = res["tidy"], res["diagnostics"]

    xev = tidy[(tidy["reg_basis"] == "new") & (tidy["powertrain"].isin(HEADLINE))]
    splits = {c: _split(xev[xev["china_category"].isin(cats)]) for c, _, cats in TIERS}
    totals = {c: int(splits[c].sum()) for c, _, _ in TIERS}

    # ---- chart ----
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
    ax.set_title(f"Chinese xEV registrations in Germany — {PERIOD}\n"
                 f"three headline tiers (§4), new regs, BEV+PHEV+EREV (source: KBA FZ 10.1)")
    ax.legend(title="powertrain", loc="upper left")
    fig.tight_layout()
    chart = OUT / f"de_{PERIOD}_china_xev_tiers.png"
    fig.savefig(chart, dpi=130)

    # ---- report ----
    print("=" * 72)
    print(f"GERMANY SLICE — KBA FZ 10.1 {PERIOD}  (vintage {VINTAGE})")
    print("=" * 72)
    print("reg_basis: all 'new' (FZ 10.1 = Neuzulassungen; used=Besitzumschreibungen, out of scope)")
    print(f"  distinct Marke ................. {diag.distinct_marke}")
    print(f"  model rows parsed ............. {diag.model_rows}")
    print(f"  emitted canonical rows ........ {diag.emitted_rows}")
    print(f"  grand total (INSGESAMT) ....... {diag.grand_total:,}")
    print(f"  SONSTIGE excluded (unattrib.) . {diag.sonstige_excluded_units:,}")
    print(f"  reconciles to grand total ..... {diag.reconciled}")
    print(f"  suppressed cells (./()/ ) ..... {diag.suppressed_cells}")
    print(f"china-linked units ............. {diag.china_rows:,}")
    print(f"outputs ........................ {[p.name for p in res['paths'].values()]}, {chart.name}")

    print("\n-- Three headline tiers (new regs, xEV = BEV+PHEV+EREV) --")
    for c, name, _ in TIERS:
        s = splits[c]
        extra = "  [reference only]" if c == "T3" else ""
        print(f"   {c} {name:13s} = {totals[c]:>5,} xEV   "
              f"(BEV {s['BEV']:>4}, PHEV {s['PHEV']:>4}, EREV {s['EREV']:>3}){extra}")
    print(f"   rebadge increment (T2-T1) ... +{totals['T2'] - totals['T1']:,}")
    print(f"   owned increment   (T3-T2) ... +{totals['T3'] - totals['T2']:,}")
    print("   EREV coding: KBA counts range-extenders AS Plug-in-Hybrid (no REx column) "
          "-> EREV==0, folded into PHEV.")

    print("\n-- Holder split (private vs gewerblich) --")
    print(f"   available at brand level in FZ 10.1? {diag.holder_split_available}  "
          "(KBA publishes private/commercial only in aggregate, not per Marke)")
    print("   -> NOT applied; self-registrations (Eigenzulassungen) NOT netted out of the headline.")

    print("\n-- is_china units by category x powertrain --")
    ic = tidy[tidy["is_china"]]
    tab = ic.pivot_table(index=["china_category", "brand"], columns="powertrain",
                         values="units", aggfunc="sum", fill_value=0, sort=False)
    tab["TOTAL"] = tab.sum(axis=1)
    tab = tab.sort_values(["china_category", "TOTAL"], ascending=[True, False])
    with pd.option_context("display.max_rows", None, "display.width", 160):
        print(tab)

    print("\n-- powertrain mapping coverage --")
    if diag.unmapped_powertrain:
        print(f"   UNMAPPED -> 'other': {diag.unmapped_powertrain}")
    else:
        print("   every powertrain_raw token resolved via ref/powertrain_map.csv")

    print(f"\n-- Marke not in the China allow-list ({len(diag.unmapped_marke)} distinct -> non-China) --")
    items = sorted(diag.unmapped_marke.items(), key=lambda kv: -kv[1])
    print("   " + ", ".join(f"{m}({c})" for m, c in items))


if __name__ == "__main__":
    main()
