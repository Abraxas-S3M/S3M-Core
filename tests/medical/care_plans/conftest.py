"""Isolated care plans + reminders for MX-13 tests."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from src.medical.care_plans.service import CarePlansService, reset_care_plans_service_cache
from src.medical.care_plans.store import CarePlansStore
from src.medical.care_plans.templates import clear_template_cache
from src.medical.access_lifecycle.db import reset_access_lifecycle_cache
from src.medical.platform_hooks import clear_i18n_cache, reset_audit_chain_for_tests
from tests.medical._mx13_consent import seed_clinician_care_coordination
from src.medical.reminders.consent import reset_consent_for_tests
from src.medical.reminders.delivery import InAppDeliveryAdapter
from src.medical.reminders.seed import seed_synthetic_reminder_templates
from src.medical.reminders.service import ReminderEngine, reset_reminder_engine_cache
from src.medical.reminders.store import ReminderStore


@pytest.fixture()
def care_plans_env(monkeypatch: pytest.MonkeyPatch, tmp_path) -> Iterator[CarePlansService]:
    monkeypatch.setenv("S3M_MEDX_CARE_PLANS_DB", ":memory:")
    monkeypatch.setenv("S3M_MEDX_REMINDERS_DB", ":memory:")
    monkeypatch.setenv("S3M_MEDX_ACCESS_LIFECYCLE_DB", str(tmp_path / "lifecycle.db"))
    monkeypatch.setenv("S3M_MEDX_PLATFORM_AUDIT_DB", str(tmp_path / "audit.db"))
    reset_care_plans_service_cache()
    reset_reminder_engine_cache()
    reset_consent_for_tests()
    reset_audit_chain_for_tests()
    clear_template_cache()
    clear_i18n_cache()
    store = ReminderStore(":memory:")
    engine = ReminderEngine(store=store, in_app=InAppDeliveryAdapter())
    seed_synthetic_reminder_templates(engine)
    from src.medical.reminders import service as reminders_service

    monkeypatch.setattr(reminders_service, "get_reminder_engine", lambda: engine)
    reset_access_lifecycle_cache()
    seed_clinician_care_coordination(
        db_path=str(tmp_path / "lifecycle.db"),
        patient_refs=("synthetic", "syn-patient-cp-1"),
    )
    svc = CarePlansService(store=CarePlansStore(":memory:"))
    yield svc
    reset_care_plans_service_cache()
    if hasattr(reminders_service.get_reminder_engine, "cache_clear"):
        reset_reminder_engine_cache()
    reset_consent_for_tests()
    clear_template_cache()
