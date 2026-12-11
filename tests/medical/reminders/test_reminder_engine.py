"""MX-08 reminder engine — scheduling, consent, escalation (synthetic only)."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from src.medical.platform_hooks import schedule_notification, t
from src.medical.reminders.consent import record_channel_consent
from src.medical.reminders.models import RoutineWindowPreference
from src.medical.reminders.scheduling import (
    effective_fire_time,
    expand_rule_occurrences,
    shift_for_quiet_hours,
)
from src.medical.reminders.service import ReminderEngine


def test_rrule_expansion_respects_timezone_dst(reminder_engine: ReminderEngine) -> None:
    """Daily RRULE in US/Eastern yields instants that survive DST boundaries."""
    start = datetime(2026, 3, 7, 12, 0, tzinfo=timezone.utc)
    end = datetime(2026, 3, 12, 12, 0, tzinfo=timezone.utc)
    occ = expand_rule_occurrences(
        rrule="FREQ=DAILY;COUNT=3",
        fire_at=None,
        timezone="America/New_York",
        range_start=start,
        range_end=end,
    )
    assert len(occ) >= 2
    assert all(dt.tzinfo is not None for dt in occ)


def test_quiet_hours_shift_local(reminder_engine: ReminderEngine) -> None:
    instant = datetime(2026, 6, 1, 3, 30, tzinfo=timezone.utc)
    shifted = shift_for_quiet_hours(instant, ("22:00", "07:00"), "America/New_York")
    assert shifted != instant
    assert shifted > instant


def test_routine_window_defers_fire_time(reminder_engine: ReminderEngine) -> None:
    pref = RoutineWindowPreference(
        preference_id="rw-test",
        patient_id="patient-1",
        label="prayer",
        timezone="UTC",
        window_start="12:00",
        window_end="12:30",
        shift_policy="defer_until_after",
    )
    nominal = datetime(2026, 6, 1, 12, 15, tzinfo=timezone.utc)
    effective = effective_fire_time(
        nominal,
        timezone="UTC",
        quiet_hours=None,
        routine_prefs=[pref],
    )
    assert effective >= datetime(2026, 6, 1, 12, 30, tzinfo=timezone.utc)


def test_schedule_and_in_app_delivery(reminder_engine: ReminderEngine) -> None:
    fire_at = "2026-01-15T10:00:00+00:00"
    ref = schedule_notification(
        patient_id="synthetic-patient-1",
        reminder_kind="reading",
        template_key="rpm_reading",
        fire_at=fire_at,
        timezone="UTC",
        channels=["in_app"],
    )
    assert ref.rule_id
    summary = reminder_engine.run_due(as_of="2026-01-15T10:05:00+00:00")
    assert summary["delivered"] == 1
    inbox = reminder_engine.in_app_adapter.list_for_patient("synthetic-patient-1")
    assert len(inbox) == 1
    assert "DRAFT" in inbox[0]["body"]


def test_external_channel_requires_consent(reminder_engine: ReminderEngine) -> None:
    schedule_notification(
        patient_id="synthetic-patient-2",
        reminder_kind="reading",
        template_key="rpm_reading",
        fire_at="2026-02-01T09:00:00+00:00",
        timezone="UTC",
        channels=["sms"],
    )
    first = reminder_engine.run_due(as_of="2026-02-01T09:05:00+00:00", simulate_miss=False)
    assert first["delivered"] == 0
    assert reminder_engine.sms_adapter.recorded == []


def test_external_channel_delivers_after_consent(reminder_engine: ReminderEngine) -> None:
    record_channel_consent(
        patient_id="synthetic-patient-3",
        category="reminder_delivery",
        purpose="routine_care_reminders",
        channels=("sms",),
        granted_at="2026-01-01T00:00:00+00:00",
    )
    schedule_notification(
        patient_id="synthetic-patient-3",
        reminder_kind="reading",
        template_key="rpm_reading",
        fire_at="2026-03-01T09:00:00+00:00",
        timezone="UTC",
        channels=["sms"],
    )
    summary = reminder_engine.run_due(as_of="2026-03-01T09:05:00+00:00")
    assert summary["delivered"] == 1
    assert len(reminder_engine.sms_adapter.recorded) == 1


def test_critical_escalation_after_retries(reminder_engine: ReminderEngine) -> None:
    schedule_notification(
        patient_id="synthetic-patient-4",
        reminder_kind="reading",
        template_key="rpm_reading",
        fire_at="2026-04-01T08:00:00+00:00",
        timezone="UTC",
        channels=["in_app"],
        critical=True,
        escalation_team_id="rpm-care-team",
    )
    as_of = "2026-04-01T08:00:00+00:00"
    for _ in range(3):
        reminder_engine.run_due(as_of=as_of, simulate_miss=True)
        as_of = "2026-04-01T23:59:00+00:00"
    tasks = reminder_engine._store.list_escalation_tasks(patient_id="synthetic-patient-4")  # noqa: SLF001
    assert len(tasks) == 1
    assert tasks[0].team_id == "rpm-care-team"


def test_i18n_reminder_strings() -> None:
    assert "reminder" in t("reminder.reading.subject", "en").lower()
