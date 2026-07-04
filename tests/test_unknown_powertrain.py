"""The UNKNOWN powertrain rule (SPEC §5): valid in the schema, counted in tier/brand
views, but NEVER present in a powertrain-split aggregate.
"""
import pandas as pd

from src import aggregate as agg
from src.schema import HEADLINE_XEV, Powertrain, Registration, is_headline_xev


def _row(**kw):
    base = dict(country="IT", period="2026-05", brand_raw="BYD", brand="BYD",
                is_china=True, china_group="BYD", china_category="brand",
                powertrain_raw="n/d", powertrain="unknown", model_raw=None, model=None,
                units=10, reg_basis="new", source="mit", vintage="2026-06-16")
    base.update(kw)
    return base


def test_unknown_is_valid_but_not_headline():
    assert Powertrain.UNKNOWN.value == "unknown"
    assert Powertrain.UNKNOWN not in HEADLINE_XEV
    assert not is_headline_xev(Powertrain.UNKNOWN)
    Registration(**_row())  # UNKNOWN is a valid canonical value


def test_powertrain_split_excludes_unknown():
    df = pd.DataFrame([
        _row(powertrain="BEV", powertrain_raw="BEV", units=5),
        _row(powertrain="PHEV", powertrain_raw="PHEV", units=3),
        _row(powertrain="unknown", units=100),
    ])
    split, excluded = agg.powertrain_split(df)
    assert "unknown" not in set(split["powertrain"])     # never masquerades as a powertrain
    assert excluded == 100                               # surfaced for the footnote
    assert int(split["units"].sum()) == 8


def test_powertrain_split_by_dimension_still_excludes_unknown():
    df = pd.DataFrame([
        _row(brand="BYD", powertrain="BEV", powertrain_raw="BEV", units=5),
        _row(brand="EMC", powertrain="unknown", units=7),
    ])
    split, excluded = agg.powertrain_split(df, by=["brand"])
    assert "unknown" not in set(split["powertrain"])
    assert excluded == 7
