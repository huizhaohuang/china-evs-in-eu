"""Mapping tests: brand & powertrain normalisation + ref-table headers (SPEC §4)."""
import csv
from pathlib import Path

import pytest

from src.normalize import (
    BRANDS_HEADER,
    EVENTS_HEADER,
    POWERTRAIN_MAP_HEADER,
    load_brands,
    load_powertrain_map,
    normalize_brand,
    normalize_powertrain,
)
from src.schema import ChinaCategory, Powertrain

REF = Path(__file__).resolve().parent.parent / "ref"


# --- committed ref tables have exactly the expected headers ------------------

@pytest.mark.parametrize(
    "filename,expected",
    [
        ("brands.csv", BRANDS_HEADER),
        ("powertrain_map.csv", POWERTRAIN_MAP_HEADER),
        ("events.csv", EVENTS_HEADER),
    ],
)
def test_ref_table_headers(filename, expected):
    with open(REF / filename, newline="", encoding="utf-8") as fh:
        header = tuple(next(csv.reader(fh)))
    assert header == expected


# --- brand mapping (against a small seeded fixture) --------------------------

BRANDS_FIXTURE = (
    "brand_raw_pattern,brand,group,ownership_country,is_china,china_category\n"
    r"^BYD,BYD,BYD,CN,true,brand" "\n"
    r"MG|MG\s?MOTOR,MG,SAIC,CN,true,brand" "\n"
    "VOLVO,Volvo,Geely,CN,true,owned\n"
    "VOLKSWAGEN,Volkswagen,VW Group,DE,false,\n"
)

POWERTRAIN_FIXTURE = (
    "country,powertrain_raw,powertrain\n"
    "ES,BEV,BEV\n"
    "ES,Electrico,BEV\n"
    "DE,Elektro,BEV\n"
    "DE,Plug-in-Hybrid,PHEV\n"
    "NL,Benzine,other\n"
)


@pytest.fixture()
def brand_rules(tmp_path):
    p = tmp_path / "brands.csv"
    p.write_text(BRANDS_FIXTURE, encoding="utf-8")
    return load_brands(p)


@pytest.fixture()
def pmap(tmp_path):
    p = tmp_path / "powertrain_map.csv"
    p.write_text(POWERTRAIN_FIXTURE, encoding="utf-8")
    return load_powertrain_map(p)


def test_brand_exact_chinese(brand_rules):
    info = normalize_brand("BYD", brand_rules)
    assert info.brand == "BYD"
    assert info.group == "BYD"
    assert info.is_china is True
    assert info.china_category is ChinaCategory.BRAND


def test_brand_case_insensitive_and_alias(brand_rules):
    info = normalize_brand("mg motor", brand_rules)
    assert info.brand == "MG"
    assert info.group == "SAIC"
    assert info.china_category is ChinaCategory.BRAND


def test_brand_owned_category(brand_rules):
    info = normalize_brand("Volvo", brand_rules)
    assert info.is_china is True
    assert info.china_category is ChinaCategory.OWNED


def test_brand_western_non_china(brand_rules):
    info = normalize_brand("Volkswagen", brand_rules)
    assert info.is_china is False
    assert info.china_category is None


def test_brand_unknown_falls_back(brand_rules):
    info = normalize_brand("  Rivian  ", brand_rules)
    assert info.brand == "Rivian"
    assert info.is_china is False
    assert info.china_category is None
    assert info.group is None


def test_brand_first_match_wins(brand_rules):
    # "^BYD" anchored should match "BYD ATTO 3" before any later rule.
    info = normalize_brand("BYD ATTO 3", brand_rules)
    assert info.brand == "BYD"


# --- powertrain mapping ------------------------------------------------------

def test_powertrain_direct(pmap):
    assert normalize_powertrain("ES", "BEV", pmap) is Powertrain.BEV


def test_powertrain_native_label_and_case(pmap):
    assert normalize_powertrain("ES", "electrico", pmap) is Powertrain.BEV
    assert normalize_powertrain("de", "Elektro", pmap) is Powertrain.BEV
    assert normalize_powertrain("DE", "plug-in-hybrid", pmap) is Powertrain.PHEV


def test_powertrain_country_scoped(pmap):
    # "Benzine" only mapped for NL; same label unmapped elsewhere -> other.
    assert normalize_powertrain("NL", "Benzine", pmap) is Powertrain.OTHER  # maps to other anyway
    assert normalize_powertrain("ES", "Benzine", pmap) is Powertrain.OTHER


def test_powertrain_unmapped_falls_back_to_other(pmap):
    assert normalize_powertrain("ES", "Hydrogen", pmap) is Powertrain.OTHER


def test_loaders_reject_wrong_header(tmp_path):
    bad = tmp_path / "brands.csv"
    bad.write_text("wrong,header\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_brands(bad)
