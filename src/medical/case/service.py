"""Process-wide MEDX case replay service (synthetic demo ledger)."""

from __future__ import annotations

from functools import lru_cache

from src.medical.case.fixtures import seed_replay_demo_case
from src.medical.case.replay import MedxCaseReplayService
from src.medical.case.store import MedxCaseStore

_DEMO_SEEDED = False


@lru_cache(maxsize=1)
def get_medx_case_store() -> MedxCaseStore:
    return MedxCaseStore(db_path=":memory:")


@lru_cache(maxsize=1)
def get_medx_case_replay_service() -> MedxCaseReplayService:
    global _DEMO_SEEDED
    store = get_medx_case_store()
    if not _DEMO_SEEDED:
        seed_replay_demo_case(store)
        _DEMO_SEEDED = True
    return MedxCaseReplayService(store)