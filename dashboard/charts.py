"""Pure chart/data builders for the §8 dashboard (NO streamlit import).

Reads only committed derived tables under data/processed/ + ref/events.csv, so the
same builders power both the Streamlit app and the headless preview renderer.

Charting rules (SPEC §8):
  * Cross-country & per-country use ALL-POWERTRAIN China units (like-for-like, incl. IT).
  * Absent history shows as GAPS, never zeros (we never zero-fill missing months).
  * BEV/PHEV split is ES/NL/DE only (IT excluded — no fuel dimension).
  * Tariff reference lines are BEV-scope only (views 4 and per-country).
"""
from __future__ import annotations

from pathlib import Path

import altair as alt
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
PROCESSED = ROOT / "data/processed"
REF = ROOT / "ref"

TIERS = {  # label -> (tier value in the CSVs, china_category set)
    "T1 — Chinese brands": ("T1_brand", {"brand"}),
    "T2 — Chinese manufacturers (+rebadge)": ("T2_brand_rebadge", {"brand", "rebadge"}),
    "T3 — + Chinese-owned (reference)": ("T3_plus_owned", {"brand", "rebadge", "owned"}),
}
HEADLINE_PT = ["BEV", "PHEV", "EREV"]
SOURCES = {
    "ES": ("DGT — Dirección General de Tráfico", "Open microdata", "https://www.dgt.es"),
    "NL": ("RDW — Gekentekende voertuigen (Open Data)", "CC-0", "https://opendata.rdw.nl"),
    "DE": ("KBA — Kraftfahrt-Bundesamt (FZ 10.1)", "Free / official", "https://www.kba.de"),
    "IT": ("MIT — Ministero Infrastrutture e Trasporti", "Government open data", "https://www.mit.gov.it"),
}
_GREEN = {"BEV": "#1b7837", "PHEV (incl. EREV)": "#7fbf7b"}

# --- consistent, colour-blind-aware palette + one shared chart style ----------
_FONT = "-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, sans-serif"
COUNTRY_RANGE = {"ES": "#009E73", "NL": "#CC79A7", "DE": "#0072B2", "IT": "#D55E00"}
TIER_RANGE = {"T1_brand": "#1b7837", "T2_brand_rebadge": "#74C476", "T3_plus_owned": "#BAE4B3"}


def _country_color():
    return alt.Color("country:N", title="Country", sort=list(COUNTRY_RANGE),
                     scale=alt.Scale(domain=list(COUNTRY_RANGE), range=list(COUNTRY_RANGE.values())))


def _style(ch):
    """One readable style for every chart: system font, light grid, bottom legend
    (mobile-friendly), generous title. Purely cosmetic — no data is touched."""
    return (ch
            .configure_view(stroke=None, continuousHeight=320)
            .configure_axis(labelFont=_FONT, titleFont=_FONT, labelFontSize=12,
                            titleFontSize=12, gridColor="#ECEFEC", domainColor="#CBD3CD",
                            tickColor="#CBD3CD", labelColor="#3A4A43", titleColor="#16241D")
            .configure_legend(labelFont=_FONT, titleFont=_FONT, labelFontSize=12,
                              titleFontSize=12, orient="bottom", columns=4, labelLimit=160)
            .configure_title(font=_FONT, fontSize=15, anchor="start", color="#16241D",
                             fontWeight=600, offset=10)
            .configure_range(category={"scheme": "tableau10"}))


# --------------------------------------------------------------------------- loaders
def _coerce(df: pd.DataFrame) -> pd.DataFrame:
    """pandas 3.0 reads strings as Arrow StringDtype, which Altair 5 can't sanitize.
    Cast string columns back to plain object so charts render."""
    s = df.select_dtypes(include=["string"]).columns
    if len(s):
        df[s] = df[s].astype(object)
    return df


def _csv(name: str) -> pd.DataFrame:
    return _coerce(pd.read_csv(PROCESSED / name))


def load_totals() -> pd.DataFrame:
    return _csv("view_china_brand_totals.csv")


def load_xev() -> pd.DataFrame:
    return _csv("view_china_xev_split.csv")


def load_by_brand() -> pd.DataFrame:
    return _csv("view_china_brand_totals_by_brand.csv")


def load_market() -> pd.DataFrame:
    return _csv("market_totals.csv")


def load_events() -> pd.DataFrame:
    ev = _coerce(pd.read_csv(REF / "events.csv"))
    return ev[ev["scope"].str.upper() == "BEV"].copy()


def load_xev_footnote() -> str:
    p = PROCESSED / "view_china_xev_split.README.md"
    return p.read_text(encoding="utf-8").strip() if p.exists() else \
        "xEV split excludes IT (no fuel dimension; powertrain=unknown)."


def _date(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["date"] = pd.to_datetime(df["period"] + "-01")
    return df


def coverage(totals: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for c, g in totals.groupby("country"):
        per = sorted(g["period"].unique())
        rows.append({"country": c, "start": per[0], "end": per[-1], "months": len(per)})
    return pd.DataFrame(rows).sort_values("start")


def _tariff_rules():
    ev = load_events()
    if ev.empty:
        return None
    ev["date"] = pd.to_datetime(ev["date"])
    return alt.Chart(ev).mark_rule(color="crimson", strokeDash=[5, 4]).encode(
        x="date:T", tooltip=["date", "event"])


# --------------------------------------------------------------------------- views
def chart_cross_country(totals, market, tier_value, measure="units"):
    """View 1 — all-powertrain China-brand units OR share by country, monthly."""
    d = _date(totals[totals["tier"] == tier_value])
    if measure == "share":
        d = d.merge(market, on=["country", "period"])
        d["value"] = 100 * d["units"] / d["total_market_units"]
        ytitle = "China-brand share of market (%)"
    else:
        d["value"] = d["units"]
        ytitle = "China-brand registrations (units, all powertrains)"
    yfmt = ".1f" if measure == "share" else "~s"
    # mark_line over only-present months -> absent history is a gap, never a zero.
    ch = alt.Chart(d).mark_line(point=alt.OverlayMarkDef(size=22), strokeWidth=2.5).encode(
        x=alt.X("date:T", title="Month"),
        y=alt.Y("value:Q", title=ytitle, axis=alt.Axis(format=yfmt)),
        color=_country_color(),
        tooltip=["country", "period", alt.Tooltip("value:Q", title=measure, format=",.1f")],
    ).properties(height=380, title=f"China-brand {measure} by country — {tier_value}")
    return _style(ch)


XEV_COUNTRIES = ["ES", "NL", "DE"]  # IT excluded — no fuel dimension


def chart_bev_phev(xev, tier_value, country):
    """View 4 — one country's stacked BEV vs PHEV(incl. EREV) over time + tariff lines.

    ES/NL/DE only (IT has no fuel split). Layered (area + BEV-scope tariff rules);
    not faceted, so the two datasets coexist.
    """
    d = xev[(xev["tier"] == tier_value) & (xev["country"] == country)
            & (xev["powertrain"].isin(HEADLINE_PT))].copy()
    d["bucket"] = d["powertrain"].where(d["powertrain"] == "BEV", "PHEV (incl. EREV)")
    d = _date(d.groupby(["period", "bucket"], as_index=False)["units"].sum())
    area = alt.Chart(d).mark_area(opacity=0.9).encode(
        x=alt.X("date:T", title="Month"),
        y=alt.Y("units:Q", title="xEV units", stack=True, axis=alt.Axis(format="~s")),
        color=alt.Color("bucket:N", title="Powertrain",
                        scale=alt.Scale(domain=list(_GREEN), range=list(_GREEN.values()))),
        tooltip=["period", "bucket", alt.Tooltip("units:Q", format=",.0f")])
    rules = _tariff_rules()
    chart = alt.layer(area, rules) if rules is not None else area
    return _style(chart.properties(
        height=340, title=f"{country} — BEV vs PHEV (incl. EREV); red lines = EU BEV tariffs"))


def chart_brand(by_brand, brands, cats):
    """View 2 — selected China brands: units over time (summed across countries)."""
    d = by_brand[by_brand["china_category"].isin(cats) & by_brand["brand"].isin(brands)]
    d = _date(d.groupby(["brand", "period"], as_index=False)["units"].sum())
    ch = alt.Chart(d).mark_line(point=alt.OverlayMarkDef(size=20), strokeWidth=2.5).encode(
        x=alt.X("date:T", title="Month"),
        y=alt.Y("units:Q", title="Registrations (all powertrains)", axis=alt.Axis(format="~s")),
        color=alt.Color("brand:N", title="Brand"),
        tooltip=["brand", "period", alt.Tooltip("units:Q", format=",.0f")]).properties(
        height=380, title="China brands over time (all countries, all powertrains)")
    return _style(ch)


def chart_model(by_brand, country, brand):
    """View 3 — raw model names within a brand/country (NOT harmonised, §2)."""
    d = by_brand[(by_brand["country"] == country) & (by_brand["brand"] == brand)]
    d = d[d["model_raw"].notna()]
    if d.empty:
        return None
    d = _date(d.groupby(["model_raw", "period"], as_index=False)["units"].sum())
    ch = alt.Chart(d).mark_line(point=alt.OverlayMarkDef(size=20), strokeWidth=2.5).encode(
        x=alt.X("date:T", title="Month"),
        y=alt.Y("units:Q", title="Registrations", axis=alt.Axis(format="~s")),
        color=alt.Color("model_raw:N", title="Raw model"),
        tooltip=["model_raw", "period", alt.Tooltip("units:Q", format=",.0f")]).properties(
        height=380, title=f"{brand} models in {country} — raw names, not harmonised (§2)")
    return _style(ch)


def chart_per_country(totals, country):
    """View 5 — one country, all three tiers over time + BEV-scope tariff lines."""
    d = _date(totals[totals["country"] == country])
    line = alt.Chart(d).mark_line(point=alt.OverlayMarkDef(size=20), strokeWidth=2.5).encode(
        x=alt.X("date:T", title="Month"),
        y=alt.Y("units:Q", title="China-brand units (all powertrains)", axis=alt.Axis(format="~s")),
        color=alt.Color("tier:N", title="§4 tier", sort=list(TIER_RANGE),
                        scale=alt.Scale(domain=list(TIER_RANGE), range=list(TIER_RANGE.values()))),
        tooltip=["tier", "period", alt.Tooltip("units:Q", format=",.0f")])
    rules = _tariff_rules()
    chart = alt.layer(line, rules) if rules is not None else line
    return _style(chart.properties(height=380, title=f"{country} — China-brand by tier (red lines = EU BEV tariffs)"))
