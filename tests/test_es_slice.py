"""ES-slice tests: committed ref tables + loader composition + aggregation.

These use tiny synthetic inputs only — they never touch the 128 MB raw file
(git-ignored, not in CI).
"""
import pandas as pd
import pytest

from src.aggregate import aggregate, validate_frame
from src.loaders.es import compose_powertrain_raw
from src.normalize import (
    load_brands,
    load_powertrain_map,
    normalize_brand,
    normalize_powertrain,
)
from src.schema import CANONICAL_COLUMNS, ChinaCategory, Powertrain

BRANDS = "ref/brands.csv"
PMAP = "ref/powertrain_map.csv"


@pytest.mark.parametrize("token,expected", [
    ("BEV", Powertrain.BEV),
    ("PHEV", Powertrain.PHEV),
    ("REEV", Powertrain.EREV),    # DGT REEV == our EREV
    ("HEV", Powertrain.HEV),
    ("FCEV", Powertrain.OTHER),   # hydrogen -> other
    ("PROP:2", Powertrain.BEV),   # electric, uncategorised -> inferred BEV
    ("PROP:0", Powertrain.OTHER),
    ("PROP:1", Powertrain.OTHER),
    ("PROP:BLANK", Powertrain.OTHER),
])
def test_es_powertrain_map(token, expected):
    pmap = load_powertrain_map(PMAP)
    assert normalize_powertrain("ES", token, pmap) is expected


def test_compose_powertrain_raw_precedence():
    assert compose_powertrain_raw("0", "HEV") == "HEV"     # category wins
    assert compose_powertrain_raw("0", "PHEV") == "PHEV"
    assert compose_powertrain_raw("2", "") == "PROP:2"     # blank cat -> fuel code
    assert compose_powertrain_raw("", "") == "PROP:BLANK"


@pytest.mark.parametrize("raw,brand,is_china,cat", [
    ("BYD", "BYD", True, ChinaCategory.BRAND),
    ("MG ROEWE", "MG", True, ChinaCategory.BRAND),
    ("VOLVO", "Volvo", True, ChinaCategory.OWNED),
    ("EBRO", "Ebro", True, ChinaCategory.REBADGE),
    ("YOOUDOOO", "Yooudooo", True, ChinaCategory.BRAND),  # BAW-affiliated Chinese brand
    ("VOLKSWAGEN", "VOLKSWAGEN", False, None),   # unknown -> fallback, not China
    ("KG MOBILITY", "KG MOBILITY", False, None),  # Korean, must NOT be China
])
def test_es_brand_map(raw, brand, is_china, cat):
    rules = load_brands(BRANDS)
    info = normalize_brand(raw, rules)
    assert (info.brand, info.is_china, info.china_category) == (brand, is_china, cat)


def test_yooudooo_and_emc_are_distinct_groups():
    """YOOUDOOO (BAW, ES) and EMC (Yudo, IT) are both Chinese but NOT the same
    group — verified not-linked despite the similar 'Yudo' name (SPEC follow-up)."""
    rules = load_brands(BRANDS)
    yoo = normalize_brand("YOOUDOOO", rules)
    emc = normalize_brand("EMC", rules)
    assert yoo.group == "BAW" and emc.group == "Yudo"
    assert yoo.group != emc.group


def test_aggregate_sums_units_and_validates():
    # two BYD BEV vehicles + one VW petrol -> 2 tidy rows, units summed
    rows = []
    base = dict(country="ES", period="2026-04", model_raw=None, model=None,
                units=1, reg_basis="new", source="dgt", vintage="2026-06-15")
    rows.append({**base, "brand_raw": "BYD", "brand": "BYD", "is_china": True,
                 "china_group": "BYD", "china_category": "brand",
                 "powertrain_raw": "BEV", "powertrain": "BEV"})
    rows.append({**base, "brand_raw": "BYD", "brand": "BYD", "is_china": True,
                 "china_group": "BYD", "china_category": "brand",
                 "powertrain_raw": "BEV", "powertrain": "BEV"})
    rows.append({**base, "brand_raw": "VOLKSWAGEN", "brand": "VOLKSWAGEN", "is_china": False,
                 "china_group": None, "china_category": None,
                 "powertrain_raw": "PROP:0", "powertrain": "other"})
    df = pd.DataFrame(rows)[list(CANONICAL_COLUMNS)]
    tidy = aggregate(df)
    assert len(tidy) == 2
    byd = tidy[tidy["brand"] == "BYD"].iloc[0]
    assert int(byd["units"]) == 2
    records = validate_frame(tidy)   # must satisfy the canonical schema
    assert len(records) == 2
