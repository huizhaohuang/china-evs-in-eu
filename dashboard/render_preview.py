"""Headless preview of view 1 and view 4 (no browser / no streamlit).

Saves HTML (always) and PNG (if vl-convert is available) under dashboard/_preview/,
and prints a numeric check that the post-2024 PHEV pivot is visible in ES/DE.

Run:  python dashboard/render_preview.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import charts  # noqa: E402

OUT = Path(__file__).resolve().parent / "_preview"
OUT.mkdir(exist_ok=True)


def save(chart, stem):
    chart.save(str(OUT / f"{stem}.html"))
    note = "html"
    try:
        chart.save(str(OUT / f"{stem}.png"), ppi=120)
        note = "html+png"
    except Exception as e:  # vl-convert not installed
        note = f"html (png skipped: {str(e)[:40]})"
    print(f"  {stem}: {note}")


def main():
    totals, market, xev = charts.load_totals(), charts.load_market(), charts.load_xev()

    print("Rendering previews ->", OUT)
    save(charts.chart_cross_country(totals, market, "T1_brand", "units"), "view1_cross_country_units")
    save(charts.chart_cross_country(totals, market, "T1_brand", "share"), "view1_cross_country_share")
    save(charts.chart_bev_phev(xev, "T1_brand", "ES"), "view4_bev_phev_ES")
    save(charts.chart_bev_phev(xev, "T1_brand", "DE"), "view4_bev_phev_DE")
    save(charts.chart_per_country(totals, "DE"), "view5_per_country_DE")
    save(charts.chart_per_country(totals, "ES"), "view5_per_country_ES")

    # --- verify the PHEV pivot is visible in ES (2019+) and DE (2021+) ---
    d = xev[(xev["tier"] == "T1_brand") & (xev["powertrain"].isin(["BEV", "PHEV", "EREV"]))].copy()
    d["bucket"] = d["powertrain"].where(d["powertrain"] == "BEV", "PHEV")
    d["year"] = d["period"].str.slice(0, 4)
    print("\nPHEV-pivot check — China-brand T1 xEV by year (BEV vs PHEV incl. EREV):")
    for country in ["ES", "DE"]:
        g = (d[d["country"] == country].groupby(["year", "bucket"])["units"].sum()
             .unstack(fill_value=0))
        g["PHEV_share_%"] = (100 * g.get("PHEV", 0) / g.sum(axis=1)).round(1)
        print(f"\n  {country}:")
        print(g.to_string())


if __name__ == "__main__":
    main()
