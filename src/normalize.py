"""Brand & powertrain mapping (SPEC §4).

Pure functions over the hand-maintained reference tables in `ref/`. These absorb
the per-country taxonomy mess and the China-definition decision so the loaders
stay thin. No network, no side effects.

    rules   = load_brands("ref/brands.csv")
    pmap    = load_powertrain_map("ref/powertrain_map.csv")
    binfo   = normalize_brand("BYD", rules)
    pt      = normalize_powertrain("ES", "BEV", pmap)
"""
from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from .schema import ChinaCategory, Powertrain

BRANDS_HEADER = (
    "brand_raw_pattern",
    "brand",
    "group",
    "ownership_country",
    "is_china",
    "china_category",
)
POWERTRAIN_MAP_HEADER = ("country", "powertrain_raw", "powertrain")
EVENTS_HEADER = ("date", "event", "scope", "source", "url")

_TRUE = {"true", "1", "yes", "y", "t"}


@dataclass(frozen=True)
class BrandRule:
    """One row of brands.csv, with its pattern pre-compiled."""

    pattern: re.Pattern
    brand: str
    group: Optional[str]
    ownership_country: Optional[str]
    is_china: bool
    china_category: Optional[ChinaCategory]


@dataclass(frozen=True)
class BrandInfo:
    """Result of normalising a raw brand string."""

    brand: str
    group: Optional[str]
    is_china: bool
    china_category: Optional[ChinaCategory]


def _opt(value: str) -> Optional[str]:
    value = (value or "").strip()
    return value or None


def load_brands(path: str | Path) -> list[BrandRule]:
    """Load brand rules. Order matters: first matching pattern wins."""
    rules: list[BrandRule] = []
    with open(path, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        _require_header(reader.fieldnames, BRANDS_HEADER, path)
        for row in reader:
            cat = _opt(row["china_category"])
            rules.append(
                BrandRule(
                    pattern=re.compile(row["brand_raw_pattern"].strip(), re.IGNORECASE),
                    brand=row["brand"].strip(),
                    group=_opt(row["group"]),
                    ownership_country=_opt(row["ownership_country"]),
                    is_china=(row["is_china"] or "").strip().lower() in _TRUE,
                    china_category=ChinaCategory(cat) if cat else None,
                )
            )
    return rules


def normalize_brand(brand_raw: str, rules: list[BrandRule]) -> BrandInfo:
    """Map a raw brand to canonical brand info via first matching pattern.

    Unknown brands fall back to the stripped raw string, flagged non-Chinese.
    """
    for rule in rules:
        if rule.pattern.search(brand_raw):
            return BrandInfo(
                brand=rule.brand,
                group=rule.group,
                is_china=rule.is_china,
                china_category=rule.china_category,
            )
    return BrandInfo(
        brand=brand_raw.strip(),
        group=None,
        is_china=False,
        china_category=None,
    )


def load_powertrain_map(path: str | Path) -> dict[tuple[str, str], Powertrain]:
    """Load (country, powertrain_raw) -> Powertrain. Keys are case-folded."""
    mapping: dict[tuple[str, str], Powertrain] = {}
    with open(path, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        _require_header(reader.fieldnames, POWERTRAIN_MAP_HEADER, path)
        for row in reader:
            key = (row["country"].strip().upper(), row["powertrain_raw"].strip().lower())
            mapping[key] = Powertrain(row["powertrain"].strip())
    return mapping


def normalize_powertrain(
    country: str,
    powertrain_raw: str,
    mapping: dict[tuple[str, str], Powertrain],
) -> Powertrain:
    """Map a country's native fuel label to the canonical enum.

    Unmapped labels fall back to `other` so totals still reconcile.
    """
    key = (country.strip().upper(), powertrain_raw.strip().lower())
    return mapping.get(key, Powertrain.OTHER)


def _require_header(fieldnames, expected: tuple[str, ...], path) -> None:
    actual = tuple(fieldnames or ())
    if actual != expected:
        raise ValueError(
            f"{path}: header {actual} does not match expected {expected}"
        )
