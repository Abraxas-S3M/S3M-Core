"""Shared store wiring for operational scorecard API and tests."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from src.medical.imaging_operational.episode_store import ImagingOperationalStore
from src.medical.imaging_operational.scorecard import ImagingOperationalScorecardService


def operational_db_path() -> Path:
    raw = (os.environ.get("S3M_MEDX_OPERATIONAL_SCORECARD_DB") or "data/medx_imaging_operational/scorecard.sqlite3").strip()
    return Path(raw)


@lru_cache(maxsize=1)
def get_imaging_operational_store() -> ImagingOperationalStore:
    return ImagingOperationalStore(operational_db_path())


@lru_cache(maxsize=1)
def get_imaging_operational_scorecard_service() -> ImagingOperationalScorecardService:
    return ImagingOperationalScorecardService(get_imaging_operational_store())