"""Italy vertical slice (SPEC §10): MIT month via the canonical pipeline.

IT rows carry powertrain=UNKNOWN (MIT publishes no fuel split, SPEC §5). UNKNOWN
counts in the brand/tier view below but is excluded from any powertrain-split
aggregate (shown via aggregate.powertrain_split + footnote).

Run from repo root:  python scripts/build_it_slice.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src import aggregate as agg  # noqa: E402
from src import pipeline  # noqa: E402

PERIOD = "2026-05"
VINTAGE = "2026-06-16"
PDF = ROOT / "data/raw/mit" / PERIOD / "nuovo.pdf"
OUT = ROOT / "data/processed"

TIERS = [
    ("T1", "brand", {"brand"}),
    ("T2", "brand+rebadge", {"brand", "rebadge"}),
    ("T3", "+owned", {"brand", "rebadge", "owned"}),
]


def main() -> None:
    res = pipeline.run("IT", PERIOD, PDF, vintage=VINTAGE, out_dir=OUT)
    tidy, diag = res["tidy"], res["diagnostics"]

    # Tier view counts ALL units incl. UNKNOWN (no powertrain filter).
    totals = {c: int(tidy.loc[tidy["china_category"].isin(cats), "units"].sum())
              for c, _, cats in TIERS}

    # ---- chart: three tiers on TOTAL regs (powertrain not provided by MIT) ----
    fig, ax = plt.subplots(figsize=(8, 6))
    labels = [f"{c}\n{name}" for c, name, _ in TIERS]
    vals = [totals[c] for c, _, _ in TIERS]
    bars = ax.bar(labels, vals, color=["#1b7837", "#5aae61", "#a6dba0"])
    for b, v in zip(bars, vals):
        ax.text(b.get_x() + b.get_width() / 2, v + max(vals) * 0.01, f"{v:,}",
                ha="center", va="bottom", fontweight="bold")
    ax.set_ylabel("New passenger-car registrations (units, ALL powertrains)")
    ax.set_title(f"Chinese-brand registrations in Italy — {PERIOD}\n"
                 f"three §4 tiers, new regs (source: MIT). powertrain=UNKNOWN (no fuel split)")
    fig.tight_layout()
    chart = OUT / f"it_{PERIOD}_china_brand_tiers.png"
    fig.savefig(chart, dpi=130)

    # ---- powertrain-split aggregate (UNKNOWN excluded, per SPEC §5) ----
    split, excluded = agg.powertrain_split(tidy)

    # ---------------------------- report ----------------------------
    print("=" * 74)
    print(f"ITALY SLICE — MIT 'Mercato del Nuovo' {PERIOD}  (vintage {VINTAGE})")
    print("=" * 74)
    print("reg_basis: all 'new'; powertrain: UNKNOWN (MIT has no alimentazione, SPEC §5)")
    print("\n-- Reconciliation (parse before emit) --")
    print(f"   parsed total ............ {diag.parsed_total:,}   MIT TOTALE {diag.stated_total:,}   "
          f"reconciles {diag.reconciled}")
    print(f"   outputs ................. {[p.name for p in res['paths'].values()]}, {chart.name}")

    print("\n-- Three §4 tiers (TOTAL new regs; UNKNOWN powertrain INCLUDED in tier view) --")
    for c, name, _ in TIERS:
        extra = "  [reference only]" if c == "T3" else ""
        print(f"   {c} {name:13s} = {totals[c]:>6,}{extra}")
    print(f"   >> T2 - T1 (REBADGE weight) ... +{totals['T2'] - totals['T1']:,}  (DR/EVO + EMC)")
    print(f"   >> T3 - T2 (owned)  .......... +{totals['T3'] - totals['T2']:,}")

    print("\n-- China-linked marche (units, by tier) --")
    ic = tidy[tidy["is_china"]].sort_values(["china_category", "units"], ascending=[True, False])
    for _, r in ic.iterrows():
        print(f"   {r['china_category']:8s} {r['brand_raw']:16s} {int(r['units']):>6,}  (group={r['china_group']})")

    print("\n-- Powertrain-split aggregate (SPEC §5 UNKNOWN rule) --")
    print(f"   powertrains present in split: {sorted(split['powertrain'].unique())}")
    print(f"   *** FOOTNOTE: {excluded:,} IT units with powertrain=UNKNOWN EXCLUDED from this split ***")
    print("   (MIT supplies no fuel field; UNKNOWN never appears as a powertrain.)")


if __name__ == "__main__":
    main()
