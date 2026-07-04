"""IT-slice tests: MIT bulletin parsing, Italian numbers, marca/rebadge mapping.

Pure functions on synthetic text — never opens the real MIT PDF (git-ignored).
"""
import pytest

from src.loaders import it
from src.normalize import load_brands, normalize_brand
from src.schema import ChinaCategory

BRANDS = "ref/brands.csv"


@pytest.mark.parametrize("s,n", [("837", 837), ("1.789", 1789), ("150.096", 150096), ("15.197", 15197)])
def test_parse_amount(s, n):
    assert it.parse_amount(s) == n


@pytest.mark.parametrize("line,expected", [
    ("BYD 6.019 4.01 1.945 1.39 209.46 23.446 2.97 7.599 1.05 208.54", ("BYD", 6019)),
    ("ALFA ROMEO 1.789 1.19 2.497 1.79 -28.35 11.362 1.44 14.264 1.97 -20.34", ("ALFA ROMEO", 1789)),
    ("DR/EVO 2.030 1.35 1.800 1.29 12.78 9.000 1.14 8.000 1.11 12.50", ("DR/EVO", 2030)),
    ("TESLA MOTORS 654 0.44 855 0.61 -23.51 5.495 0.70 4.771 0.66 15.18", ("TESLA MOTORS", 654)),
    ("OMODA/JAECOO 3.975 2.65 988 0.71 302.33 16.820 2.13 3.983 0.55 322.29", ("OMODA/JAECOO", 3975)),
    ("2026 % 2025 % VAR (%) 2026 % 2025 % VAR (%)", None),     # header line -> no row
    ("MERCATO DEL NUOVO", None),
])
def test_extract_marca_units(line, expected):
    assert it.extract_marca_units(line) == expected


def test_rows_from_lines_and_total():
    lines = [
        "DATI STATISTICI DELLE IMMATRICOLAZIONI DI AUTOVETTURE DEL MESE DI MAGGIO 2026",
        "MARCHE MAGGIO GENNAIO - MAGGIO",
        "2026 % 2025 % VAR (%) 2026 % 2025 % VAR (%)",
        "BYD 6.019 4.01 1.945 1.39 209.46 23.446 2.97 7.599 1.05 208.54",
        "DR/EVO 2.030 1.35 1.800 1.29 12.78 9.000 1.14 8.000 1.11 12.50",
        "ALTRE 2.276 1.52 1.507 1.08 51.03 10.313 1.30 7.123 0.99 44.78",
        "TOTALE 150.096 100.00 139.445 100.00 7.64 790.301 100.00 722.508 100.00 9.38",
    ]
    rows, total = it.rows_from_lines(lines)
    assert total == 150096
    assert rows == [("BYD", 6019), ("DR/EVO", 2030), ("ALTRE", 2276)]


@pytest.mark.parametrize("marca,brand,is_china,cat", [
    ("BYD", "BYD", True, ChinaCategory.BRAND),
    ("OMODA/JAECOO", "Omoda", True, ChinaCategory.BRAND),     # combined MIT label
    ("DR/EVO", "DR", True, ChinaCategory.REBADGE),            # rebadge, visible in MIT
    ("EMC", "EMC", True, ChinaCategory.REBADGE),              # Yudo importer
    ("ICKX", "Ickx", True, ChinaCategory.REBADGE),            # DR-group
    ("VOLVO", "Volvo", True, ChinaCategory.OWNED),
    ("TESLA MOTORS", "TESLA MOTORS", False, None),            # US
    ("CUPRA", "CUPRA", False, None),                          # Spanish
    ("DACIA", "DACIA", False, None),                          # must NOT match ^DR
])
def test_it_marca_map(marca, brand, is_china, cat):
    info = normalize_brand(marca, load_brands(BRANDS))
    assert (info.brand, info.is_china, info.china_category) == (brand, is_china, cat)


def test_build_rows_tiers_and_reconcile():
    rows = [("BYD", 6019), ("MG", 5360), ("DR/EVO", 2030), ("EMC", 837),
            ("VOLVO", 1474), ("FIAT", 15197), ("ALTRE", 2276)]
    stated = sum(u for _, u in rows)
    df, diag = it.build_rows(rows, stated, period="2026-05", vintage="2026-06-16",
                             rules=load_brands(BRANDS))
    assert diag.reconciled is True
    assert diag.powertrain_available is False
    assert set(df["reg_basis"]) == {"new"}

    def tier(cats):
        return int(df.loc[df["china_category"].isin(cats), "units"].sum())
    t1 = tier({"brand"})
    t2 = tier({"brand", "rebadge"})
    t3 = tier({"brand", "rebadge", "owned"})
    assert t1 == 6019 + 5360                 # BYD + MG
    assert t2 - t1 == 2030 + 837             # rebadge weight DR/EVO + EMC
    assert t3 - t2 == 1474                   # owned Volvo
    assert "FIAT" in diag.unmapped_marche and "ALTRE" in diag.unmapped_marche

    # IT emits canonical rows with powertrain=UNKNOWN (SPEC §5), and they validate.
    from src.aggregate import validate_frame
    from src.schema import CANONICAL_COLUMNS
    assert list(df.columns) == list(CANONICAL_COLUMNS)
    assert set(df["powertrain"]) == {"unknown"}
    assert set(df["powertrain_raw"]) == {"n/d"}
    validate_frame(df)
