"""DE-slice tests: KBA FZ 10.1 parsing, residual 'other', Marke mapping.

Builds a tiny synthetic FZ 10.1 workbook in tmp_path — never touches the real
176 KB KBA file (git-ignored, not in CI).
"""
import openpyxl
import pytest

from src.aggregate import validate_frame
from src.loaders import de
from src.normalize import load_brands, load_powertrain_map, normalize_brand, normalize_powertrain
from src.schema import ChinaCategory, Powertrain

BRANDS = "ref/brands.csv"
PMAP = "ref/powertrain_map.csv"


@pytest.mark.parametrize("token,expected", [
    ("Elektro (BEV)", Powertrain.BEV),
    ("Plug-in-Hybrid", Powertrain.PHEV),
    ("Hybrid (ohne Plug-in)", Powertrain.HEV),
    ("andere", Powertrain.OTHER),
])
def test_de_powertrain_map(token, expected):
    pmap = load_powertrain_map(PMAP)
    assert normalize_powertrain("DE", token, pmap) is expected


@pytest.mark.parametrize("marke,brand,is_china,cat", [
    ("MG ROEWE", "MG", True, ChinaCategory.BRAND),     # KBA spelling
    ("GWM", "GWM", True, ChinaCategory.BRAND),          # added for DE
    ("JAC", "JAC", True, ChinaCategory.BRAND),          # added for DE
    ("JAECOO", "Jaecoo", True, ChinaCategory.BRAND),    # ^JAC\b must NOT swallow JAECOO
    ("MAXUS", "Maxus", True, ChinaCategory.BRAND),
    ("VOLVO", "Volvo", True, ChinaCategory.OWNED),
    ("TOGG", "TOGG", False, None),                      # Turkish
    ("VINFAST", "VINFAST", False, None),                # Vietnamese
    ("KGM", "KGM", False, None),                        # Korean (KG Mobility)
])
def test_de_marke_map(marke, brand, is_china, cat):
    rules = load_brands(BRANDS)
    info = normalize_brand(marke, rules)
    assert (info.brand, info.is_china, info.china_category) == (brand, is_china, cat)


# literal 1-based columns (the loader detects these by label, not position)
MARKE, MODELL, TOTAL, HEV, PHEV, BEV = 2, 3, 4, 19, 28, 37


def _build_fz101(path, header_row=9):
    """Build a minimal FZ 10.1. `header_row` lets tests exercise the row-offset
    drift (KBA shifts the Marke/Modellreihe header row between releases)."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "FZ 10.1"
    grp = header_row - 1  # group-label row sits directly above the header row
    ws.cell(grp, TOTAL, "Insgesamt")
    ws.cell(grp, HEV, "Hybridantrieb \n(ohne Plug-in-Hybrid)")
    ws.cell(grp, PHEV, "Plug-in-Hybridantrieb")
    ws.cell(grp, BEV, "mit Elektroantrieb (BEV)")
    ws.cell(header_row, MARKE, "Marke")
    ws.cell(header_row, MODELL, "Modellreihe")

    r0 = header_row  # first data row is header_row+1; cell rows are 1-based

    def row(r, marke, modell, total, hev, phev, bev):
        if marke is not None:
            ws.cell(r, MARKE, marke)
        if modell is not None:
            ws.cell(r, MODELL, modell)
        ws.cell(r, TOTAL, total)
        ws.cell(r, HEV, hev)
        ws.cell(r, PHEV, phev)
        ws.cell(r, BEV, bev)

    row(r0 + 1, "BYD", "SEAL U", 1127, "-", 1042, 85)      # PHEV 1042, BEV 85
    row(r0 + 2, None, "DOLPHIN", 111, "-", "-", 111)        # BEV 111
    row(r0 + 3, "BYD ZUSAMMEN", None, 1238, "-", 1042, 196)  # subtotal -> skipped
    row(r0 + 4, "VW", "GOLF", 100, "-", "-", "-")           # other 100, not China
    row(r0 + 5, "VW ZUSAMMEN", None, 100, "-", "-", "-")     # skipped
    row(r0 + 6, "GWM", "ORA", 10, 2, 1, 3)                  # BEV3 PHEV1 HEV2 other4
    row(r0 + 7, "GWM ZUSAMMEN", None, 10, 2, 1, 3)           # skipped
    row(r0 + 8, "SONSTIGE", None, 5, "-", "-", "-")          # excluded misc
    row(r0 + 9, "NEUZULASSUNGEN INSGESAMT", None, 1353, 2, 1043, 199)  # grand total
    # Hinweis prose that merely MENTIONS the keywords must NOT zero the real values
    ws.cell(r0 + 10, MARKE, "Die Anzahl zu SONSTIGE sowie INSGESAMT siehe Hinweis")
    wb.save(path)


def test_de_load_parses_and_reconciles(tmp_path):
    xlsx = tmp_path / "fz10.xlsx"
    _build_fz101(xlsx)
    df, diag = de.load(xlsx, period="2026-04", vintage="2026-06-15",
                       brands_csv=BRANDS, powertrain_csv=PMAP)

    assert diag.distinct_marke == 3              # BYD, VW, GWM
    assert diag.model_rows == 4                  # SEAL U, DOLPHIN, GOLF, ORA
    assert diag.grand_total == 1353
    assert diag.sonstige_excluded_units == 5
    assert diag.reconciled is True               # 1348 emitted + 5 SONSTIGE == 1353
    assert set(df["reg_basis"]) == {"new"}
    assert not diag.holder_split_available

    # BYD powertrain split
    byd = df[df["brand"] == "BYD"]
    pt = byd.groupby("powertrain")["units"].sum().to_dict()
    assert pt == {"PHEV": 1042, "BEV": 85 + 111}

    # GWM residual 'other' = 10 - 3 - 1 - 2 = 4
    gwm = df[df["brand"] == "GWM"].groupby("powertrain")["units"].sum().to_dict()
    assert gwm == {"BEV": 3, "PHEV": 1, "HEV": 2, "other": 4}

    # China flags
    assert df.loc[df["brand"] == "BYD", "is_china"].all()
    assert not df.loc[df["brand"] == "VW", "is_china"].any()
    assert "VW" in diag.unmapped_marke and diag.unmapped_marke["VW"] == 100

    validate_frame(df)  # canonical schema holds


@pytest.mark.parametrize("header_row", [9, 10])
def test_de_header_offset_and_note_rows_dont_zero_totals(tmp_path, header_row):
    """Header-based detection survives the KBA row-offset drift, and prose
    Hinweis rows mentioning INSGESAMT/SONSTIGE must not zero the real totals."""
    xlsx = tmp_path / f"fz10_{header_row}.xlsx"
    _build_fz101(xlsx, header_row=header_row)
    df, diag = de.load(xlsx, period="2026-04", vintage="2026-06-15",
                       brands_csv=BRANDS, powertrain_csv=PMAP)
    assert diag.header_row == header_row          # detected, not hard-coded
    assert diag.grand_total == 1353               # not zeroed by the Hinweis row
    assert diag.sonstige_excluded_units == 5
    assert diag.reconciled is True
