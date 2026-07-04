"""Canonical fact-table schema (SPEC §3).

One tidy row = (country, month, brand, powertrain, [model]) -> units.

This module is the single source of truth for the shape of a registration
record. Loaders emit `Registration` rows; aggregate/pipeline consume them.

Targets pydantic v1 (installed) but is written in the v1-compatible subset that
still works under v2.
"""
from __future__ import annotations

import re
from enum import Enum
from typing import Optional

from pydantic import BaseModel, validator


class Country(str, Enum):
    """Phase-1 markets. Add UK/FR/... here without touching the schema."""

    ES = "ES"
    DE = "DE"
    IT = "IT"
    NL = "NL"


class Powertrain(str, Enum):
    """Canonical powertrain enum. `other` keeps totals reconciling (ICE etc.).

    `unknown` is for sources that publish registrations without any fuel/powertrain
    dimension (IT/MIT — brand totals only, SPEC §5). It is NOT a powertrain; it must
    be EXCLUDED from any powertrain-split aggregate (see aggregate.powertrain_split),
    while still counting in brand/country/share/tier views.
    """

    BEV = "BEV"
    PHEV = "PHEV"
    EREV = "EREV"
    HEV = "HEV"
    OTHER = "other"
    UNKNOWN = "unknown"


class ChinaCategory(str, Enum):
    """The China definition decision (SPEC §4)."""

    BRAND = "brand"      # Chinese-origin brand (headline tier T1)
    REBADGE = "rebadge"  # European/legacy marque, Chinese product behind it (Ebro, DR-group, SWM)
    OWNED = "owned"      # Chinese-owned but Western-engineered/perceived (Volvo, Polestar...)


class Source(str, Enum):
    """Short source ids, one per country authority."""

    DGT = "dgt"  # ES
    KBA = "kba"  # DE
    MIT = "mit"  # IT
    RDW = "rdw"  # NL


# Headline "xEV" aggregate = BEV + PHEV + EREV. HEV is captured but excluded by
# default; `other` is everything else (ICE etc.).
HEADLINE_XEV: frozenset[Powertrain] = frozenset(
    {Powertrain.BEV, Powertrain.PHEV, Powertrain.EREV}
)

# Canonical column order for the fact table / parquet / csv mirror.
CANONICAL_COLUMNS: tuple[str, ...] = (
    "country",
    "period",
    "brand_raw",
    "brand",
    "is_china",
    "china_group",
    "china_category",
    "powertrain_raw",
    "powertrain",
    "model_raw",
    "model",
    "units",
    "reg_basis",
    "source",
    "vintage",
)

_PERIOD_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")        # YYYY-MM
_VINTAGE_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$")  # YYYY-MM-DD


def is_headline_xev(powertrain: Powertrain) -> bool:
    """True if this powertrain counts toward the headline xEV aggregate."""
    return Powertrain(powertrain) in HEADLINE_XEV


class Registration(BaseModel):
    """A single canonical registration fact (SPEC §3)."""

    country: Country
    period: str                                   # YYYY-MM
    brand_raw: str                                # as it appears in the source
    brand: str                                    # normalised, joins to brands.csv
    is_china: bool                                # from brands.csv
    china_group: Optional[str] = None             # parent group if Chinese
    china_category: Optional[ChinaCategory] = None
    powertrain_raw: str                           # source's native fuel label
    powertrain: Powertrain
    model_raw: Optional[str] = None
    model: Optional[str] = None
    units: int                                    # registrations
    reg_basis: str = "new"                        # flag anything else (self-reg)
    source: Source
    vintage: str                                  # when the figure was pulled

    class Config:
        extra = "forbid"            # reject unexpected columns early
        use_enum_values = False
        anystr_strip_whitespace = True

    @validator("period")
    def _period_is_year_month(cls, v: str) -> str:
        if not _PERIOD_RE.match(v):
            raise ValueError(f"period must be YYYY-MM, got {v!r}")
        return v

    @validator("vintage")
    def _vintage_is_iso_date(cls, v: str) -> str:
        if not _VINTAGE_RE.match(v):
            raise ValueError(f"vintage must be YYYY-MM-DD, got {v!r}")
        return v

    @validator("units")
    def _units_non_negative(cls, v: int) -> int:
        if v < 0:
            raise ValueError(f"units must be >= 0, got {v}")
        return v

    @validator("brand_raw", "brand", "powertrain_raw")
    def _required_str_non_empty(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("required string field must be non-empty")
        return v
