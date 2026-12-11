"""Isolated scheduling + telehealth + reminder fixtures for unit tests."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from src.medical.platform_hooks import reset_audit_chain_for_tests
from src.medical.reminders.models import ReminderTemplateVersion, TemplateApprovalStatus
from src.medical.reminders.service import ReminderEngine, reset_reminder_engine_cache
from src.medical.reminders.store import ReminderStore
from src.medical.scheduling.service import SchedulingService, reset_scheduling_service_cache
from src.medical.scheduling.store import SchedulingStore
from src.medical.telehealth.store import TelehealthStore


def _register_appointment_template(engine: ReminderEngine) -> None:
    engine.register_template(
        ReminderTemplateVersion(
            template_version_id="tv-appt-en-1",
            template_key="appointment_visit",
            version=1,
            language="en",
            body="DRAFT — clinician review required: upcoming appointment.",
            status=TemplateApprovalStatus.APPROVED,
            approver_id="clinician-synthetic",
            approved_at="2026-01-01T00:00:00+00:00",
            intended_use="synthetic_appointment_reminder",
        )
    )


@pytest.fixture()
def scheduling_service(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[SchedulingService]:
    sched_db = tmp_path / "sched.db"
    tele_db = tmp_path / "tele.db"
    rem_db = tmp_path / "rem.db"
    monkeypatch.setenv("S3M_MEDX_SCHEDULING_DB", str(sched_db))
    monkeypatch.setenv("S3M_MEDX_TELEHEALTH_DB", str(tele_db))
    monkeypatch.setenv("S3M_MEDX_REMINDERS_DB", str(rem_db))
    reset_scheduling_service_cache()
    reset_reminder_engine_cache()
    reset_audit_chain_for_tests()

    sched_store = SchedulingStore(str(sched_db))
    tele_store = TelehealthStore(str(tele_db))
    reminder_store = ReminderStore(str(rem_db))
    engine = ReminderEngine(store=reminder_store)
    _register_appointment_template(engine)
    from src.medical.reminders import service as reminder_service_mod

    monkeypatch.setattr(reminder_service_mod, "get_reminder_engine", lambda: engine)

    svc = SchedulingService(store=sched_store, telehealth_store=tele_store)
    from src.medical.scheduling import service as scheduling_service_mod

    monkeypatch.setattr(scheduling_service_mod, "get_scheduling_service", lambda: svc)
    yield svc
    reset_audit_chain_for_tests()
    from src.medical.scheduling import service as scheduling_service_mod

    if hasattr(scheduling_service_mod.get_scheduling_service, "cache_clear"):
        reset_scheduling_service_cache()
