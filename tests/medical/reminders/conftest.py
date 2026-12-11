"""Isolated in-memory reminder engine for unit tests."""

from __future__ import annotations

import os
from collections.abc import Iterator

import pytest

from src.medical.platform_hooks import reset_audit_chain_for_tests
from src.medical.reminders.consent import reset_consent_for_tests
from src.medical.reminders.delivery import InAppDeliveryAdapter
from src.medical.reminders.seed import seed_synthetic_reminder_templates
from src.medical.reminders.service import ReminderEngine, reset_reminder_engine_cache
from src.medical.reminders.store import ReminderStore


@pytest.fixture()
def reminder_engine(monkeypatch: pytest.MonkeyPatch) -> Iterator[ReminderEngine]:
    monkeypatch.setenv("S3M_MEDX_REMINDERS_DB", ":memory:")
    reset_reminder_engine_cache()
    reset_consent_for_tests()
    reset_audit_chain_for_tests()
    store = ReminderStore(":memory:")
    engine = ReminderEngine(store=store, in_app=InAppDeliveryAdapter())
    seed_synthetic_reminder_templates(engine)
    from src.medical.reminders import service as service_mod
    monkeypatch.setattr(service_mod, "get_reminder_engine", lambda: engine)
    yield engine
    if hasattr(service_mod.get_reminder_engine, "cache_clear"):
        reset_reminder_engine_cache()
    reset_consent_for_tests()
    reset_audit_chain_for_tests()
    monkeypatch.delenv("S3M_MEDX_REMINDERS_DB", raising=False)
