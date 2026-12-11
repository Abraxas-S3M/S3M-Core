"""MX-12 scheduling — booking, timezones, waitlists, cancellation."""

from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from src.medical.scheduling.booking_rules import BookingRuleViolation, assert_slot_matches
from src.medical.scheduling.models import (
    AvailabilityTemplate,
    BookingRequirements,
    ScheduledVisitType,
    ScheduleRecord,
    SlotStatus,
    VisitModality,
    WeeklyBlock,
    WaitlistStatus,
)
from src.medical.scheduling.seed import seed_demo_schedule
from src.medical.scheduling.service import DoubleBookingError, SchedulingService
from src.medical.telehealth.models import VisitStatus


def _requirements(**kwargs: object) -> BookingRequirements:
    base = {
        "visit_type": ScheduledVisitType.PRIMARY_CARE,
        "modality": VisitModality.IN_PERSON,
        "language": "en",
        "interpreter_needed": False,
    }
    base.update(kwargs)
    return BookingRequirements(**base)


def _book_first_available(svc: SchedulingService, patient_id: str) -> str:
    slots = svc.list_available_slots("sched-demo-1", _requirements())
    assert slots, "expected synthetic slots"
    appt = svc.book_appointment(
        tenant_id="synthetic-tenant-a",
        patient_id=patient_id,
        slot_id=slots[0].slot_id,
        requirements=_requirements(),
    )
    return appt.appointment_id


def test_double_booking_prevented(scheduling_service: SchedulingService) -> None:
    seed_demo_schedule(scheduling_service)
    slots = scheduling_service.list_available_slots("sched-demo-1", _requirements())
    slot_id = slots[0].slot_id
    scheduling_service.book_appointment(
        tenant_id="synthetic-tenant-a",
        patient_id="patient-a",
        slot_id=slot_id,
        requirements=_requirements(),
    )
    with pytest.raises(DoubleBookingError):
        scheduling_service.book_appointment(
            tenant_id="synthetic-tenant-a",
            patient_id="patient-b",
            slot_id=slot_id,
            requirements=_requirements(),
        )


@pytest.mark.parametrize(
    ("timezone", "start_local", "expected_hour"),
    [
        ("Asia/Riyadh", "09:00", 9),
        ("Europe/Athens", "10:00", 10),
        ("America/New_York", "08:00", 8),
    ],
)
def test_timezone_slot_expansion(
    scheduling_service: SchedulingService,
    timezone: str,
    start_local: str,
    expected_hour: int,
) -> None:
    schedule_id = f"sched-{timezone}"
    scheduling_service.create_schedule(
        ScheduleRecord(
            schedule_id=schedule_id,
            tenant_id="synthetic-tenant-a",
            practitioner_id="pract-1",
            timezone=timezone,
        )
    )
    scheduling_service.register_template(
        AvailabilityTemplate(
            template_id=f"tpl-{timezone}",
            schedule_id=schedule_id,
            practitioner_id="pract-1",
            timezone=timezone,
            slot_duration_minutes=30,
            weekly_blocks=[WeeklyBlock(day_of_week=0, start_local=start_local, end_local="11:00")],
            valid_from="2026-06-01",
            visit_types=[ScheduledVisitType.PRIMARY_CARE],
            modalities=[VisitModality.IN_PERSON],
            languages=["en"],
        )
    )
    scheduling_service.materialize_slots(
        schedule_id,
        range_start=date(2026, 6, 1),
        range_end=date(2026, 6, 7),
    )
    slots = scheduling_service.list_available_slots(
        schedule_id,
        _requirements(),
        start_after="2026-06-01T00:00:00+00:00",
    )
    assert slots
    local_start = scheduling_service.slot_start_in_timezone(slots[0])
    assert local_start.tzinfo == ZoneInfo(timezone)
    assert local_start.hour == expected_hour


def test_waitlist_offer_ordering(scheduling_service: SchedulingService) -> None:
    seed_demo_schedule(scheduling_service)
    first = scheduling_service.join_waitlist(
        tenant_id="synthetic-tenant-a",
        patient_id="wl-patient-1",
        schedule_id="sched-demo-1",
        requirements=_requirements(),
    )
    second = scheduling_service.join_waitlist(
        tenant_id="synthetic-tenant-a",
        patient_id="wl-patient-2",
        schedule_id="sched-demo-1",
        requirements=_requirements(interpreter_needed=True),
    )
    assert first.position < second.position
    appt_id = _book_first_available(scheduling_service, "booked-patient")
    cancel_result = scheduling_service.cancel_appointment(appt_id)
    offer = cancel_result["waitlist_offer"]
    assert offer is not None
    assert offer["patient_id"] == "wl-patient-1"
    assert offer["status"] == WaitlistStatus.OFFERED.value


def test_cancellation_propagates_telehealth_and_waitlist(
    scheduling_service: SchedulingService,
) -> None:
    seed_demo_schedule(scheduling_service)
    slots = scheduling_service.list_available_slots(
        "sched-demo-1",
        _requirements(modality=VisitModality.VIRTUAL),
    )
    appt = scheduling_service.book_appointment(
        tenant_id="synthetic-tenant-a",
        patient_id="virtual-patient",
        slot_id=slots[0].slot_id,
        requirements=_requirements(modality=VisitModality.VIRTUAL),
    )
    assert appt.telehealth_visit_id
    visit = scheduling_service._telehealth_store.get_visit(appt.telehealth_visit_id)  # noqa: SLF001
    assert visit is not None
    assert visit.status == VisitStatus.SCHEDULED

    scheduling_service.join_waitlist(
        tenant_id="synthetic-tenant-a",
        patient_id="wl-patient-3",
        schedule_id="sched-demo-1",
        requirements=_requirements(modality=VisitModality.VIRTUAL),
    )
    result = scheduling_service.cancel_appointment(appt.appointment_id)
    visit_after = scheduling_service._telehealth_store.get_visit(appt.telehealth_visit_id)  # noqa: SLF001
    assert visit_after is not None
    assert visit_after.status == VisitStatus.CANCELLED
    assert result["waitlist_offer"] is not None
    freed = scheduling_service._store.get_slot(appt.slot_id)  # noqa: SLF001
    assert freed is not None
    assert freed.status in (SlotStatus.HELD, SlotStatus.FREE)


def test_interpreter_booking_rule(scheduling_service: SchedulingService) -> None:
    seed_demo_schedule(scheduling_service)
    slots = scheduling_service.list_available_slots("sched-demo-1", _requirements())
    with pytest.raises(BookingRuleViolation):
        assert_slot_matches(slots[0], _requirements(language="fr"))


def test_virtual_visit_created(scheduling_service: SchedulingService) -> None:
    seed_demo_schedule(scheduling_service)
    slots = scheduling_service.list_available_slots(
        "sched-demo-1",
        _requirements(modality=VisitModality.VIRTUAL),
    )
    appt = scheduling_service.book_appointment(
        tenant_id="synthetic-tenant-a",
        patient_id="virtual-2",
        slot_id=slots[0].slot_id,
        requirements=_requirements(modality=VisitModality.VIRTUAL),
    )
    assert appt.telehealth_visit_id
    assert appt.reminder_rule_id
    assert "DRAFT" in appt.fhir_appointment.get("comment", "")


def test_scheduling_health_route(monkeypatch: pytest.MonkeyPatch) -> None:
    import os

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from src.api.medical_scheduling_routes import router
    from src.medical.workflow import dependencies as deps
    from src.medical.workflow.fixture_registry import resolve_fixture_principal

    monkeypatch.setenv("S3M_MEDX_API_ENABLED", "true")
    monkeypatch.setenv("S3M_MEDX_WORKFLOW_ENABLED", "true")
    from src.medical.workflow.fixture_registry import MEDX_FIXTURE_DEMO_TOKEN

    principal = resolve_fixture_principal("care-team-imaging-lead", MEDX_FIXTURE_DEMO_TOKEN)
    assert principal is not None
    app = FastAPI()
    app.include_router(router, prefix="/api/medx")
    app.dependency_overrides[deps.get_medx_workflow_fixture_principal] = lambda: principal
    client = TestClient(app)
    resp = client.get("/api/medx/scheduling/health")
    assert resp.status_code == 200
    assert resp.json()["domain"] == "scheduling"
