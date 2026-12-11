"""Synthetic schedules for demos and unit tests."""

from __future__ import annotations

from datetime import date

from src.medical.scheduling.models import (
    AvailabilityTemplate,
    ScheduledVisitType,
    ScheduleRecord,
    VisitModality,
    WeeklyBlock,
)
from src.medical.scheduling.service import SchedulingService


def seed_demo_schedule(svc: SchedulingService, *, tenant_id: str = "synthetic-tenant-a") -> dict[str, str]:
    schedule = ScheduleRecord(
        schedule_id="sched-demo-1",
        tenant_id=tenant_id,
        practitioner_id="practitioner-riyadh-1",
        timezone="Asia/Riyadh",
    )
    svc.create_schedule(schedule)
    template = AvailabilityTemplate(
        template_id="tpl-demo-1",
        schedule_id=schedule.schedule_id,
        practitioner_id=schedule.practitioner_id,
        timezone=schedule.timezone,
        slot_duration_minutes=30,
        weekly_blocks=[
            WeeklyBlock(day_of_week=0, start_local="09:00", end_local="12:00"),
            WeeklyBlock(day_of_week=2, start_local="14:00", end_local="17:00"),
        ],
        valid_from="2026-01-01",
        visit_types=[ScheduledVisitType.PRIMARY_CARE, ScheduledVisitType.FOLLOW_UP],
        modalities=[VisitModality.IN_PERSON, VisitModality.VIRTUAL],
        languages=["en", "ar"],
        interpreter_available=True,
    )
    svc.register_template(template)
    from datetime import timedelta

    start = date(2026, 6, 1)
    svc.materialize_slots(schedule.schedule_id, range_start=start, range_end=start + timedelta(days=27))
    return {"schedule_id": schedule.schedule_id, "template_id": template.template_id}
