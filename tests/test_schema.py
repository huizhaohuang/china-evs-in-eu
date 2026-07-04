"""Schema tests for the canonical fact table (SPEC §3)."""
import pytest
from pydantic import ValidationError

from src.schema import (
    CANONICAL_COLUMNS,
    ChinaCategory,
    Country,
    HEADLINE_XEV,
    Powertrain,
    Registration,
    Source,
    is_headline_xev,
)


def _valid_kwargs(**overrides):
    base = dict(
        country="ES",
        period="2024-03",
        brand_raw="BYD",
        brand="BYD",
        is_china=True,
        china_group="BYD",
        china_category="brand",
        powertrain_raw="BEV",
        powertrain="BEV",
        model_raw="Dolphin",
        model="Dolphin",
        units=123,
        reg_basis="new",
        source="dgt",
        vintage="2024-04-01",
    )
    base.update(overrides)
    return base


def test_minimal_valid_row_parses():
    row = Registration(**_valid_kwargs())
    assert row.country is Country.ES
    assert row.powertrain is Powertrain.BEV
    assert row.china_category is ChinaCategory.BRAND
    assert row.source is Source.DGT


def test_optional_fields_default_to_none():
    row = Registration(
        **_valid_kwargs(
            china_group=None,
            china_category=None,
            model_raw=None,
            model=None,
        )
    )
    assert row.china_group is None
    assert row.china_category is None
    assert row.model is None
    # reg_basis has a default
    row2 = Registration(**{k: v for k, v in _valid_kwargs().items() if k != "reg_basis"})
    assert row2.reg_basis == "new"


@pytest.mark.parametrize("bad_period", ["2024-3", "2024/03", "2024-13", "202403", "2024-00"])
def test_bad_period_rejected(bad_period):
    with pytest.raises(ValidationError):
        Registration(**_valid_kwargs(period=bad_period))


@pytest.mark.parametrize("bad_vintage", ["2024-04", "2024/04/01", "20240401", "2024-13-01"])
def test_bad_vintage_rejected(bad_vintage):
    with pytest.raises(ValidationError):
        Registration(**_valid_kwargs(vintage=bad_vintage))


def test_bad_country_rejected():
    with pytest.raises(ValidationError):
        Registration(**_valid_kwargs(country="FR"))


def test_bad_powertrain_rejected():
    with pytest.raises(ValidationError):
        Registration(**_valid_kwargs(powertrain="MHEV"))


def test_negative_units_rejected():
    with pytest.raises(ValidationError):
        Registration(**_valid_kwargs(units=-1))


def test_empty_required_string_rejected():
    with pytest.raises(ValidationError):
        Registration(**_valid_kwargs(brand=""))


def test_extra_field_rejected():
    with pytest.raises(ValidationError):
        Registration(**_valid_kwargs(unexpected="x"))


def test_headline_xev_membership():
    assert HEADLINE_XEV == {Powertrain.BEV, Powertrain.PHEV, Powertrain.EREV}
    assert is_headline_xev(Powertrain.BEV)
    assert is_headline_xev("PHEV")
    assert not is_headline_xev(Powertrain.HEV)
    assert not is_headline_xev(Powertrain.OTHER)


def test_canonical_columns_match_model_fields():
    assert set(CANONICAL_COLUMNS) == set(Registration.__fields__)
    assert len(CANONICAL_COLUMNS) == len(Registration.__fields__)
