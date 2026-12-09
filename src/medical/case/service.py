"""Process-wide MEDX case replay service (synthetic demo ledger)."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from src.medical.case.fixtures import CASE_ID, seed_replay_demo_case
from src.medical.case.replay import MedxCaseReplayService
from src.medical.case.store import MedxCaseStore

_DEMO_SEEDED = False


def _case_db_path() -> str:
    override = (os.environ.get("S3M_MEDX_CASE_DB") or "").strip()
    if override:
        return override
    return str(Path("data/medical/medx_case_ledger.db"))


@lru_cache(maxsize=1)
def get_medx_case_store() -> MedxCaseStore:
    path = _case_db_path()
    if path != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    return MedxCaseStore(db_path=path)


@lru_cache(maxsize=1)
def get_medx_case_replay_service() -> MedxCaseReplayService:
    global _DEMO_SEEDED
    store = get_medx_case_store()
    if not _DEMO_SEEDED:
        if not store.fetch_events_as_of_current(CASE_ID):
            seed_replay_demo_case(store)
        _DEMO_SEEDED = True
    return MedxCaseReplayService(store)


def clear_medx_case_service_caches() -> None:
    global _DEMO_SEEDED
    _DEMO_SEEDED = False
    get_medx_case_store.cache_clear()  # type: ignore[attr-defined]
    get_medx_case_replay_service.cache_clear()  # type: ignore[attr-defined]