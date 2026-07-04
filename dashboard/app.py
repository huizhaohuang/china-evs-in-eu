"""China-EVs-in-EU dashboard (SPEC §8) — six views.

Decoupled from the ETL: reads ONLY committed derived tables under data/processed/
(the view CSVs) + ref/events.csv. Never the pipeline, raw microdata, or the
combined registrations table. Chart logic lives in dashboard/charts.py (no
streamlit), so it can also be rendered headlessly.

Run:  streamlit run dashboard/app.py     (hosting target: Streamlit Cloud)
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd  # only for small in-view tables
import streamlit as st

from charts import (
    SOURCES, TIERS, XEV_COUNTRIES, chart_bev_phev, chart_brand, chart_cross_country,
    chart_model, chart_per_country, coverage, load_by_brand, load_events, load_market,
    load_totals, load_xev, load_xev_footnote,
)

ROOT = Path(__file__).resolve().parent.parent

METHOD = """
- **xEV (headline)** = BEV + PHEV + EREV. Non-plug hybrids (HEV) and ICE are
  captured but excluded from the headline.
- **§4 tiers** — **T1** Chinese brands (BYD, MG, Leapmotor…); **T2** + *rebadge*
  (European badge, Chinese product: DR/EVO, Ebro, EMC, SWM…); **T3** + Chinese-*owned*
  Western brands (Volvo, Polestar, Smart, Lotus — reference only).
- **IT powertrain gap** — MIT publishes brand totals only, no fuel split, so Italian
  rows are `powertrain = unknown`: counted in all-powertrain totals & shares, but
  **excluded from the BEV/PHEV split**.
- **EREV is ES-only** — only Spain's source codes range-extenders separately
  (REEV→EREV); NL/DE fold them into PHEV; IT has no fuel split.
- **Share** = named China brands ÷ the full reconciled market total (incl. each
  source's SONSTIGE/ALTRE residual). Numerator stays named-brand only.
- **Coverage is not uniform** (see start months); raw per-vehicle microdata is
  never published — only aggregated tables.
"""


def _split_frontmatter(text: str):
    """Tiny YAML-frontmatter splitter (no dependency)."""
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) == 3:
            meta = dict(
                line.split(":", 1) for line in parts[1].strip().splitlines() if ":" in line)
            return {k.strip(): v.strip() for k, v in meta.items()}, parts[2].strip()
    return {}, text


@st.cache_data
def _data():
    return (load_totals(), load_xev(), load_by_brand(), load_market(), load_events())


def _sidebar_reference(cov: pd.DataFrame):
    """Persistent sidebar: data sources & licenses + method & caveats (every view)."""
    ci = cov.set_index("country")
    with st.sidebar.expander("📚 Data sources & licenses", expanded=False):
        for c, (name, lic, link) in SOURCES.items():
            win = f"{ci.loc[c, 'start']}→{ci.loc[c, 'end']}" if c in ci.index else "—"
            st.markdown(f"**{c}** — [{name}]({link})  \n{lic} · coverage {win}")
        st.caption("Raw per-vehicle microdata is never published — only aggregated tables (§8).")
    with st.sidebar.expander("ℹ️ Method & caveats", expanded=False):
        st.markdown(METHOD)


def main():
    st.set_page_config(page_title="Chinese EVs in Europe", page_icon="🚗", layout="wide")
    totals, xev, by_brand, market, events = _data()
    cov = coverage(totals)

    # ---- sidebar: nav + persistent reference ----
    st.sidebar.title("🚗 Chinese EVs in Europe")
    tier_label = st.sidebar.radio("China definition (§4 tier)", list(TIERS), index=0)
    tier_value, tier_cats = TIERS[tier_label]
    view = st.sidebar.radio("View", [
        "1 · Cross-country overview", "2 · Brand drill-down", "3 · Model drill-down",
        "4 · BEV vs PHEV split", "5 · Per-country", "6 · Sources & licenses"])
    st.sidebar.divider()
    _sidebar_reference(cov)

    # ---- header + coverage-honesty banner (shown on every view) ----
    st.title("Chinese-brand car registrations in Europe")
    st.caption("Spain · Netherlands · Germany · Italy — monthly new registrations, "
               "from free government sources.")
    st.info("**Coverage is not uniform** — each country starts where its free government "
            "source allows: " + "  ·  ".join(
                f"**{r.country}** {r.start}→{r.end}" for r in cov.itertuples()))

    # 1 · Cross-country overview (landing)
    if view.startswith("1"):
        st.subheader("Cross-country overview")
        measure = st.radio("Measure", ["units", "share"], horizontal=True)
        st.altair_chart(chart_cross_country(totals, market, tier_value, measure),
                        use_container_width=True)
        st.caption("All-powertrain China-brand totals (like-for-like — **includes IT**). "
                   "Share = China ÷ reconciled market total. Absent months are **gaps, not zeros**. "
                   "No tariff lines here (not BEV-scope).")

    # 2 · Brand drill-down
    elif view.startswith("2"):
        st.subheader("Brand drill-down")
        avail = by_brand[by_brand["china_category"].isin(tier_cats)]
        top = avail.groupby("brand")["units"].sum().sort_values(ascending=False).index.tolist()
        picked = st.multiselect("Brands", top, default=top[:6])
        if picked:
            st.altair_chart(chart_brand(by_brand, picked, tier_cats), use_container_width=True)
            split = (avail[avail["brand"].isin(picked)]
                     .groupby(["brand", "powertrain"])["units"].sum().unstack(fill_value=0))
            st.caption("Powertrain split where available:")
            st.dataframe(split, use_container_width=True)
            st.info(load_xev_footnote())  # IT powertrain=unknown is excluded from splits
        else:
            st.caption("Pick one or more brands above.")

    # 3 · Model drill-down
    elif view.startswith("3"):
        st.subheader("Model drill-down")
        st.caption("Raw model names — **not harmonised across markets** (SPEC §2, best-effort).")
        c1, c2 = st.columns(2)
        country = c1.selectbox("Country", sorted(by_brand["country"].unique()))
        brands = sorted(by_brand[by_brand["country"] == country]["brand"].unique())
        brand = c2.selectbox("Brand", brands)
        ch = chart_model(by_brand, country, brand)
        if ch is None:
            st.warning(f"No model-level data for {brand} in {country} "
                       "(IT / MIT publishes brand totals only).")
        else:
            st.altair_chart(ch, use_container_width=True)

    # 4 · BEV vs PHEV split (the pivot story)
    elif view.startswith("4"):
        st.subheader("BEV vs PHEV split — the pivot story")
        country = st.selectbox("Country (ES / NL / DE only)", XEV_COUNTRIES)
        st.altair_chart(chart_bev_phev(xev, tier_value, country), use_container_width=True)
        st.info(load_xev_footnote())
        st.caption("ES (2019+) and DE (2021+) show the post-2024 PHEV pivot. "
                   "Red dashed lines = EU anti-subsidy measures on Chinese **BEVs** (BEV-scope).")

    # 5 · Per-country page
    elif view.startswith("5"):
        st.subheader("Per-country")
        country = st.selectbox("Country", sorted(totals["country"].unique()))
        st.altair_chart(chart_per_country(totals, country), use_container_width=True)
        card = ROOT / "content" / f"{country.lower()}.md"
        st.divider()
        if card.exists():
            meta, body = _split_frontmatter(card.read_text(encoding="utf-8"))
            if meta.get("subsidy_covers_china"):
                st.markdown(f"**National EV subsidy covers Chinese brands:** "
                            f"{meta['subsidy_covers_china'].title()} · _as of "
                            f"{meta.get('as_of', 'n/a')}_")
            st.markdown(body)
        else:
            st.markdown(f"_Context card for {country}: TODO stub "
                        f"(content/{country.lower()}.md)._")

    # 6 · Sources & licenses
    else:
        st.subheader("Data sources & licenses")
        ci = cov.set_index("country")
        rows = [{"country": c, "source": s[0], "license": s[1], "link": s[2],
                 "coverage": f"{ci.loc[c, 'start']}…{ci.loc[c, 'end']}" if c in ci.index else "—"}
                for c, s in SOURCES.items()]
        st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
        st.markdown("**Method & caveats**")
        st.markdown(METHOD)

    # ---- persistent footer ----
    st.divider()
    st.caption("Data: DGT (ES) · RDW (NL) · KBA (DE) · MIT (IT). Aggregated tables only; "
               "raw microdata never published. Non-commercial; not monetised.")


if __name__ == "__main__":
    main()
