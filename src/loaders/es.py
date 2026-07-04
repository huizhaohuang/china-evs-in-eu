"""ES loader: DGT monthly matriculaciones microdata -> canonical Registration rows.

Source: DGT (Dirección General de Tráfico) monthly export, MATRABA per-vehicle
record (id: `dgt`). One physical row per registered vehicle. See SPEC §5.

Raw file: a fixed-width text file (714 chars/row, latin-1) inside
`export_mensual_mat_YYYYMM.zip`. 69 fields per the official record design
(MATRICULACIONES_MATRABA.pdf). We only read the handful we need.

Two reality notes that shaped the mapping (see docs/SPEC.md is unchanged):

1. **Powertrain needs TWO native fields.** `COD_PROPULSION_ITV` is coarse
   (Gasolina/Diesel/Eléctrico/...). The BEV/PHEV/EREV/HEV split lives in
   `CATEGORIA_VEHICULO_ELECTRICO` (DGT labels: BEV/PHEV/REEV/HEV/FCEV, where
   **REEV == our EREV** and **FCEV (hydrogen) -> other**). So we compose a single
   `powertrain_raw` token — the electric category when present, else `PROP:<code>`
   — and let `ref/powertrain_map.csv` resolve it. `powertrain_raw` stays a `str`,
   so the canonical schema is untouched.
2. **Passenger cars only** = `COD_TIPO == "40"` (TURISMO). 20/21/24 etc. are vans.

The monthly file's first line is a header ("Vehículos matriculados...") that the
record design says should be absent for monthly files but is present in practice;
we skip any line whose length != 714.
"""
from __future__ import annotations

import io
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import pandas as pd

from ..normalize import (
    BrandRule,
    load_brands,
    load_powertrain_map,
    normalize_brand,
    normalize_powertrain,
)
from ..schema import CANONICAL_COLUMNS

SOURCE = "dgt"
COUNTRY = "ES"
RECORD_WIDTH = 714
PASSENGER_CAR_COD_TIPO = "40"  # TURISMO

# (name, length) in record order — official MATRABA design. We slice only the
# fields we use, but keep the full table so offsets are unambiguous.
_FIELDS: tuple[tuple[str, int], ...] = (
    ("FEC_MATRICULA", 8), ("COD_CLASE_MAT", 1), ("FEC_TRAMITACION", 8),
    ("MARCA_ITV", 30), ("MODELO_ITV", 22), ("COD_PROCEDENCIA_ITV", 1),
    ("BASTIDOR_ITV", 21), ("COD_TIPO", 2), ("COD_PROPULSION_ITV", 1),
    ("CILINDRADA_ITV", 5), ("POTENCIA_ITV", 6), ("TARA", 6), ("PESO_MAX", 6),
    ("NUM_PLAZAS", 3), ("IND_PRECINTO", 2), ("IND_EMBARGO", 2),
    ("NUM_TRANSMISIONES", 2), ("NUM_TITULARES", 2), ("LOCALIDAD_VEHICULO", 24),
    ("COD_PROVINCIA_VEH", 2), ("COD_PROVINCIA_MAT", 2), ("CLAVE_TRAMITE", 1),
    ("FEC_TRAMITE", 8), ("CODIGO_POSTAL", 5), ("FEC_PRIM_MATRICULACION", 8),
    ("IND_NUEVO_USADO", 1), ("PERSONA_FISICA_JURIDICA", 1), ("CODIGO_ITV", 9),
    ("SERVICIO", 3), ("COD_MUNICIPIO_INE_VEH", 5), ("MUNICIPIO", 30), ("KW_ITV", 7),
    ("NUM_PLAZAS_MAX", 3), ("CO2_ITV", 5), ("RENTING", 1), ("COD_TUTELA", 1),
    ("COD_POSESION", 1), ("IND_BAJA_DEF", 1), ("IND_BAJA_TEMP", 1),
    ("IND_SUSTRACCION", 1), ("BAJA_TELEMATICA", 11), ("TIPO_ITV", 25),
    ("VARIANTE_ITV", 25), ("VERSION_ITV", 35), ("FABRICANTE_ITV", 70),
    ("MASA_ORDEN_MARCHA_ITV", 6), ("MASA_MAXIMA_TECNICA_ADMISIBLE_ITV", 6),
    ("CATEGORIA_HOMOLOGACION_EUROPEA_ITV", 4), ("CARROCERIA", 4), ("PLAZAS_PIE", 3),
    ("NIVEL_EMISIONES_EURO_ITV", 8), ("CONSUMO_WH_KM_ITV", 4),
    ("CLASIFICACION_REGLAMENTO_VEHICULOS_ITV", 4),
    ("CATEGORIA_VEHICULO_ELECTRICO", 4), ("AUTONOMIA_VEHICULO_ELECTRICO", 6),
    ("MARCA_VEHICULO_BASE", 30), ("FABRICANTE_VEHICULO_BASE", 50),
    ("TIPO_VEHICULO_BASE", 35), ("VARIANTE_VEHICULO_BASE", 25),
    ("VERSION_VEHICULO_BASE", 35), ("DISTANCIA_EJES_12_ITV", 4),
    ("VIA_ANTERIOR_ITV", 4), ("VIA_POSTERIOR_ITV", 4), ("TIPO_ALIMENTACION_ITV", 1),
    ("CONTRASENA_HOMOLOGACION_ITV", 25), ("ECO_INNOVACION_ITV", 1),
    ("REDUCCION_ECO_ITV", 4), ("CODIGO_ECO_ITV", 25), ("FEC_PROCESO", 8),
)


def _offsets() -> dict[str, tuple[int, int]]:
    out, pos = {}, 0
    for name, length in _FIELDS:
        out[name] = (pos, pos + length)
        pos += length
    assert pos == RECORD_WIDTH, f"field widths sum to {pos}, expected {RECORD_WIDTH}"
    return out


OFFSETS = _offsets()


@dataclass
class Diagnostics:
    """What the loader saw — so nothing is silently dropped (SPEC transparency)."""

    period: str
    total_data_rows: int = 0          # all vehicle rows in the file
    passenger_rows: int = 0           # COD_TIPO == 40
    skipped_bad_width: int = 0        # header / malformed lines
    out_of_period_rows: int = 0       # FEC_MATRICULA month != file period
    unmapped_powertrain: dict = field(default_factory=dict)   # raw -> count
    fallback_other_powertrain: int = 0
    china_rows: int = 0               # is_china == True (any category)


def compose_powertrain_raw(cod_propulsion: str, categoria_elec: str) -> str:
    """Single native token for ES (see module docstring).

    Electric category wins when present; otherwise the coarse fuel code, prefixed
    `PROP:` (blank -> `PROP:BLANK`). This is what ref/powertrain_map.csv keys on.
    """
    cat = (categoria_elec or "").strip().upper()
    if cat:
        return cat
    prop = (cod_propulsion or "").strip().upper()
    return f"PROP:{prop or 'BLANK'}"


def _ddmmyyyy_to_period(raw: str) -> str:
    """`DDMMYYYY` -> `YYYY-MM` (FEC_MATRICULA). Returns '' if unparseable."""
    raw = raw.strip()
    if len(raw) != 8 or not raw.isdigit():
        return ""
    return f"{raw[4:8]}-{raw[2:4]}"


def parse_raw(zip_path: str | Path, *, passenger_only: bool = True) -> pd.DataFrame:
    """Read the fixed-width file (from inside the zip) into the raw columns we use.

    Keeps raw immutable: reads straight from the zip, never extracts to disk.
    """
    cols = {
        "FEC_MATRICULA", "COD_CLASE_MAT", "MARCA_ITV", "MODELO_ITV", "COD_TIPO",
        "COD_PROPULSION_ITV", "IND_NUEVO_USADO", "CATEGORIA_VEHICULO_ELECTRICO",
    }
    sl = {c: OFFSETS[c] for c in cols}
    rows: list[dict] = []
    n_total = n_skip = 0
    zf = zipfile.ZipFile(zip_path)
    inner = zf.namelist()[0]
    with zf.open(inner) as fh:
        text = io.TextIOWrapper(fh, encoding="latin-1", newline="\n")
        for line in text:
            line = line.rstrip("\n").rstrip("\r")
            if len(line) != RECORD_WIDTH:
                n_skip += 1
                continue
            n_total += 1
            if passenger_only and line[sl["COD_TIPO"][0]:sl["COD_TIPO"][1]] != PASSENGER_CAR_COD_TIPO:
                continue
            rows.append({c: line[a:b].strip() for c, (a, b) in sl.items()})
    df = pd.DataFrame(rows)
    df.attrs["n_total"] = n_total
    df.attrs["n_skip"] = n_skip
    return df


def load(
    zip_path: str | Path,
    *,
    period: str,
    vintage: str,
    brands_csv: str | Path = "ref/brands.csv",
    powertrain_csv: str | Path = "ref/powertrain_map.csv",
) -> tuple[pd.DataFrame, Diagnostics]:
    """Load one month of DGT microdata into per-vehicle canonical rows.

    Returns (DataFrame[CANONICAL_COLUMNS], Diagnostics). Each row is one vehicle
    with units=1; aggregate.py collapses to the tidy fact table.

    `period` is the file's nominal month (`YYYY-MM`, from the filename). Each row's
    own period is derived from FEC_MATRICULA; rows whose month differs are flagged
    and dropped from the month (e.g. a re-registered historic vehicle).
    """
    rules: list[BrandRule] = load_brands(brands_csv)
    pmap = load_powertrain_map(powertrain_csv)
    diag = Diagnostics(period=period)

    raw = parse_raw(zip_path, passenger_only=True)
    diag.total_data_rows = raw.attrs.get("n_total", 0)
    diag.skipped_bad_width = raw.attrs.get("n_skip", 0)
    diag.passenger_rows = len(raw)

    # Row period from FEC_MATRICULA; keep only the file's month.
    raw["row_period"] = raw["FEC_MATRICULA"].map(_ddmmyyyy_to_period)
    in_period = raw["row_period"] == period
    diag.out_of_period_rows = int((~in_period).sum())
    raw = raw[in_period].copy()

    # --- powertrain (resolve on unique tokens, then map back) ---
    raw["powertrain_raw"] = [
        compose_powertrain_raw(p, c)
        for p, c in zip(raw["COD_PROPULSION_ITV"], raw["CATEGORIA_VEHICULO_ELECTRICO"])
    ]
    pt_resolved: dict[str, str] = {}
    for token in raw["powertrain_raw"].unique():
        pt = normalize_powertrain(COUNTRY, token, pmap)
        pt_resolved[token] = pt.value
        if (COUNTRY, token.strip().lower()) not in pmap:
            diag.unmapped_powertrain[token] = 0  # filled with counts below
    raw["powertrain"] = raw["powertrain_raw"].map(pt_resolved)
    for token in list(diag.unmapped_powertrain):
        diag.unmapped_powertrain[token] = int((raw["powertrain_raw"] == token).sum())
    diag.fallback_other_powertrain = sum(diag.unmapped_powertrain.values())

    # --- brand (resolve on unique raw strings) ---
    binfo = {b: normalize_brand(b, rules) for b in raw["MARCA_ITV"].unique()}
    raw["brand"] = raw["MARCA_ITV"].map(lambda b: binfo[b].brand)
    raw["is_china"] = raw["MARCA_ITV"].map(lambda b: binfo[b].is_china)
    raw["china_group"] = raw["MARCA_ITV"].map(lambda b: binfo[b].group)
    raw["china_category"] = raw["MARCA_ITV"].map(
        lambda b: binfo[b].china_category.value if binfo[b].china_category else None
    )
    diag.china_rows = int(raw["is_china"].sum())

    # --- assemble canonical per-vehicle frame ---
    out = pd.DataFrame({
        "country": COUNTRY,
        "period": period,
        "brand_raw": raw["MARCA_ITV"],
        "brand": raw["brand"],
        "is_china": raw["is_china"],
        "china_group": raw["china_group"],
        "china_category": raw["china_category"],
        "powertrain_raw": raw["powertrain_raw"],
        "powertrain": raw["powertrain"],
        "model_raw": raw["MODELO_ITV"].replace("", pd.NA),
        "model": pd.NA,  # harmonisation deferred (best-effort overlay, SPEC §2)
        "units": 1,
        "reg_basis": raw["IND_NUEVO_USADO"].map({"N": "new", "U": "used"}).fillna("new"),
        "source": SOURCE,
        "vintage": vintage,
    })[list(CANONICAL_COLUMNS)]
    return out.reset_index(drop=True), diag
