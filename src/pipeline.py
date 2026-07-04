"""Orchestrates a monthly run: load -> aggregate -> validate -> write (SPEC §9).

Spain vertical slice (SPEC §10 step 2). Country loaders are wired in one at a
time; ES is live. No network here — the raw zip is downloaded out of band into
data/raw/ (local, git-ignored).
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from . import aggregate as agg
from .loaders import de, es, it, nl

_LOADERS = {"ES": es, "NL": nl, "DE": de, "IT": it}


def run(
    country: str,
    period: str,
    raw_path: str | Path,
    *,
    vintage: str,
    out_dir: str | Path = "data/processed",
    write: bool = True,
) -> dict:
    """Run one country-month end to end.

    `raw_path` is the loader's local raw input (ES: the DGT zip; NL: the
    data/raw/rdw/<period>/ directory of fetched JSON; DE: the KBA FZ 10.1 xlsx).
    Returns a dict with the
    per-vehicle frame, the aggregated tidy table, the validated records, loader
    diagnostics, and any written paths.
    """
    loader = _LOADERS[country.upper()]
    per_vehicle, diag = loader.load(raw_path, period=period, vintage=vintage)
    tidy = agg.aggregate(per_vehicle)
    records = agg.validate_frame(tidy)  # raises if the schema is violated
    paths = {}
    if write:
        paths = agg.write_outputs(tidy, out_dir, stem=f"registrations_{country.lower()}_{period}")
    return {
        "per_vehicle": per_vehicle,
        "tidy": tidy,
        "records": records,
        "diagnostics": diag,
        "paths": paths,
    }
