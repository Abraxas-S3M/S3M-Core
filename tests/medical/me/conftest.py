"""Isolate MEDX /me tests — service singletons must not leak DB paths between cases."""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _reset_medx_singletons() -> None:
    from src.medical.me.service import clear_patient_me_service_cache
    from src.medical.me.store import clear_patient_me_store_cache
    from src.medical.scheduling.service import reset_scheduling_service_cache
    from src.medical.telehealth.service import clear_telehealth_service_cache

    clear_telehealth_service_cache()
    reset_scheduling_service_cache()
    clear_patient_me_store_cache()
    clear_patient_me_service_cache()
    yield
    clear_telehealth_service_cache()
    reset_scheduling_service_cache()
    clear_patient_me_store_cache()
    clear_patient_me_service_cache()
