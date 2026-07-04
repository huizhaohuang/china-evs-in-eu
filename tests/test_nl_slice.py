"""NL-slice tests: powertrain inference, Merk mapping, loader filters.

Synthetic inputs only — never touches the RDW API or the raw JSON files.
"""
import json

import pytest

from src.aggregate import validate_frame
from src.loaders import nl
from src.normalize import load_brands, load_powertrain_map, normalize_brand, normalize_powertrain
from src.schema import ChinaCategory, Powertrain

BRANDS = "ref/brands.csv"
PMAP = "ref/powertrain_map.csv"


@pytest.mark.parametrize("fuels,klasses,token", [
    ({"Elektriciteit"}, set(), "Elektriciteit"),                 # BEV
    ({"Benzine", "Elektriciteit"}, {"OVC-HEV"}, "OVC-HEV"),       # PHEV (klasse wins)
    ({"Benzine", "Elektriciteit"}, {"NOVC-HEV"}, "NOVC-HEV"),     # HEV
    ({"Benzine"}, set(), "Benzine"),                             # ICE
    ({"Benzine", "LPG"}, set(), "Benzine+LPG"),                  # ICE combo, sorted
    ({"Elektriciteit"}, {"OVC-HEV", "NOVC-HEV"}, "OVC-HEV"),     # priority
])
def test_compose_powertrain_raw(fuels, klasses, token):
    assert nl.compose_powertrain_raw(fuels, klasses) == token


@pytest.mark.parametrize("token,expected", [
    ("Elektriciteit", Powertrain.BEV),
    ("OVC-HEV", Powertrain.PHEV),
    ("NOVC-HEV", Powertrain.HEV),
    ("Benzine", Powertrain.OTHER),
    ("Benzine+LPG", Powertrain.OTHER),
])
def test_nl_powertrain_map(token, expected):
    pmap = load_powertrain_map(PMAP)
    assert normalize_powertrain("NL", token, pmap) is expected


@pytest.mark.parametrize("merk,brand,is_china,cat", [
    ("LYNK&CO", "Lynk & Co", True, ChinaCategory.BRAND),         # NL spelling
    ("VOYAH", "Voyah", True, ChinaCategory.BRAND),               # added for NL
    ("YUEDA-HUMAN HORIZONS", "HiPhi", True, ChinaCategory.BRAND),  # manufacturer-name match
    ("byd", "BYD", True, ChinaCategory.BRAND),                   # case-insensitive
    ("VOLVO", "Volvo", True, ChinaCategory.OWNED),
    ("CUPRA", "CUPRA", False, None),                            # Spanish, not China
    ("KG MOBILITY", "KG MOBILITY", False, None),                # Korean
    ("LUCID MOTORS", "LUCID MOTORS", False, None),              # US
])
def test_nl_merk_map(merk, brand, is_china, cat):
    rules = load_brands(BRANDS)
    info = normalize_brand(merk, rules)
    assert (info.brand, info.is_china, info.china_category) == (brand, is_china, cat)


def _write_raw(tmp_path, vehicles, fuel, imported_used=7):
    (tmp_path / "vehicles.json").write_text(json.dumps(vehicles))
    (tmp_path / "brandstof.json").write_text(json.dumps(fuel))
    (tmp_path / "meta.json").write_text(json.dumps({"n_imported_used_excluded": imported_used}))


def test_nl_load_filters_and_maps(tmp_path):
    vehicles = [
        # BYD BEV, new in 2026-04
        {"kenteken": "AA1", "merk": "BYD", "handelsbenaming": "DOLPHIN",
         "inrichting": "hatchback", "datum_eerste_toelating": "20260415"},
        # Lynk PHEV (OVC-HEV)
        {"kenteken": "AA2", "merk": "LYNK&CO", "handelsbenaming": "01",
         "inrichting": "stationwagen", "datum_eerste_toelating": "20260402"},
        # motorhome -> dropped
        {"kenteken": "AA3", "merk": "ADRIA", "handelsbenaming": "X",
         "inrichting": "kampeerwagen", "datum_eerste_toelating": "20260410"},
        # out-of-period (March) -> dropped
        {"kenteken": "AA4", "merk": "KIA", "handelsbenaming": "NIRO",
         "inrichting": "MPV", "datum_eerste_toelating": "20260331"},
        # VW petrol -> other
        {"kenteken": "AA5", "merk": "VOLKSWAGEN", "handelsbenaming": "GOLF",
         "inrichting": "hatchback", "datum_eerste_toelating": "20260420"},
    ]
    fuel = [
        {"kenteken": "AA1", "brandstof_omschrijving": "Elektriciteit", "klasse_hybride_elektrisch_voertuig": ""},
        {"kenteken": "AA2", "brandstof_omschrijving": "Benzine", "klasse_hybride_elektrisch_voertuig": "OVC-HEV"},
        {"kenteken": "AA2", "brandstof_omschrijving": "Elektriciteit", "klasse_hybride_elektrisch_voertuig": "OVC-HEV"},
        {"kenteken": "AA5", "brandstof_omschrijving": "Benzine", "klasse_hybride_elektrisch_voertuig": ""},
    ]
    _write_raw(tmp_path, vehicles, fuel)
    df, diag = nl.load(tmp_path, period="2026-04", vintage="2026-06-15",
                       brands_csv=BRANDS, powertrain_csv=PMAP)

    assert diag.kampeerwagen_excluded == 1
    assert diag.out_of_period_rows == 1
    assert diag.passenger_rows == 3          # BYD, Lynk, VW
    assert diag.imported_used_excluded == 7
    assert set(df["reg_basis"]) == {"new"}

    pt = dict(zip(df["brand"], df["powertrain"]))
    assert pt["BYD"] == "BEV"
    assert pt["Lynk & Co"] == "PHEV"
    assert pt["VOLKSWAGEN"] == "other"
    assert df.loc[df["brand"] == "BYD", "is_china"].iloc[0]
    assert not df.loc[df["brand"] == "VOLKSWAGEN", "is_china"].iloc[0]

    validate_frame(df)  # per-vehicle rows satisfy the canonical schema
