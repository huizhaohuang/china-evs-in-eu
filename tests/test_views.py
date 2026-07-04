"""§8 cross-country views: all-powertrain like-for-like total (incl. IT) vs the
xEV split (ES/NL/DE only). No view may mix IT's all-powertrain with others' xEV.
"""
import pandas as pd

from src import views


def _r(**kw):
    base = dict(country="ES", period="2026-04", brand_raw="X", brand="X",
                is_china=True, china_group="G", china_category="brand",
                powertrain_raw="r", powertrain="BEV", model_raw=None, model=None,
                units=1, reg_basis="new", source="dgt", vintage="v")
    base.update(kw)
    return base


def _frame():
    return pd.DataFrame([
        # ES China brand across powertrains (new)
        _r(country="ES", powertrain="BEV", units=100),
        _r(country="ES", powertrain="PHEV", units=50),
        _r(country="ES", powertrain="HEV", units=30),
        _r(country="ES", powertrain="other", units=20),
        _r(country="ES", china_category="owned", powertrain="BEV", units=10),
        _r(country="ES", powertrain="BEV", units=999, reg_basis="used"),   # excluded (used)
        # IT China brand, all unknown powertrain
        _r(country="IT", source="mit", powertrain="unknown", powertrain_raw="n/d", units=200),
        _r(country="IT", source="mit", china_category="rebadge", powertrain="unknown", units=40),
    ])


def test_all_powertrain_total_includes_it_and_sums_all_fuels():
    totals = views.china_brand_totals(_frame())
    es_t1 = totals.query("country=='ES' and tier=='T1_brand'")["units"].iloc[0]
    it_t1 = totals.query("country=='IT' and tier=='T1_brand'")["units"].iloc[0]
    assert es_t1 == 100 + 50 + 30 + 20          # all powertrains, new only (no used 999)
    assert it_t1 == 200                          # IT counted via its unknown rows
    it_t2 = totals.query("country=='IT' and tier=='T2_brand_rebadge'")["units"].iloc[0]
    assert it_t2 == 200 + 40


def test_xev_split_excludes_it_and_unknown():
    split, excluded = views.china_xev_split(_frame())
    assert excluded == ["IT"]
    assert "IT" not in set(split["country"])              # IT never in the xEV view
    assert "unknown" not in set(split["powertrain"])      # unknown never a powertrain
    es_t1 = split.query("country=='ES' and tier=='T1_brand'")
    assert int(es_t1["units"].sum()) == 100 + 50          # BEV+PHEV only (HEV/other excluded)


def test_no_view_mixes_it_allpowertrain_with_others_xev():
    df = _frame()
    split, excluded = views.china_xev_split(df)
    totals = views.china_brand_totals(df)
    # the like-for-like measure is all-powertrain for EVERY country (incl. the xEV ones)
    assert set(totals["measure"]) == {"all_powertrain"}
    # the xEV measure contains no excluded (unknown-only) country
    assert not set(split["country"]) & set(excluded)
