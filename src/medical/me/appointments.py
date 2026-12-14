"""Patient appointment list — scheduling store scoped by verified binding."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import List

from src.medical.me.models import MeAppointmentItem, MePractitionerSummary
from src.medical.scheduling.models import VisitModality
from src.medical.scheduling.service import SchedulingService
from src.medical.scheduling.worklist import _resolve_clinician
from src.medical.telehealth.models import VisitStatus
from src.medical.telehealth.store import TelehealthStore


def _parse_iso(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def _channel(modality: VisitModality) -> str:
    return "telehealth" if modality == VisitModality.VIRTUAL else "clinic"


def _visit_status(visit_id: str, store: TelehealthStore | None) -> VisitStatus | None:
    if not store or not visit_id:
        return None
    visit = store.get_visit(visit_id)
    if visit is None:
        return None
    return visit.status


def can_patient_join_telehealth(
    *,
    visit_id: str | None,
    appointment_start: str,
    telehealth_store: TelehealthStore,
    now: datetime | None = None,
) -> tuple[bool, str | None]:
    """Join allowed only for joinable visit states and within a synthetic pre-start window."""
    if not visit_id:
        return False, None
    visit = telehealth_store.get_visit(visit_id)
    if visit is None:
        return False, None
    if visit.status in {VisitStatus.CANCELLED, VisitStatus.COMPLETED, VisitStatus.NO_SHOW}:
        return False, "Visit is not open for patient join."
    clock = now or datetime.now(timezone.utc)
    start = _parse_iso(appointment_start)
    if start.tzinfo is None:
        start = start.replace(tzinfo=timezone.utc)
    minutes_until = (start - clock).total_seconds() / 60.0
    if minutes_until > 60:
        return False, "Join opens within 60 minutes of the scheduled start."
    if minutes_until < -120:
        return False, "Visit join window has closed."
    if visit.status in {VisitStatus.SCHEDULED, VisitStatus.CHECKED_IN, VisitStatus.IN_PROGRESS}:
        return True, None
    return False, "Visit is not ready for patient join."


def list_patient_appointments(
    svc: SchedulingService,
    *,
    tenant_id: str,
    patient_id: str,
    when: str,
    telehealth_store: TelehealthStore,
) -> List[MeAppointmentItem]:
    now = datetime.now(timezone.utc)
    appts = svc._store.list_appointments_for_patient(patient_id)
    appts = [a for a in appts if a.tenant_id == tenant_id]
    items: list[MeAppointmentItem] = []
    for appt in appts:
        start_dt = _parse_iso(appt.start)
        if start_dt.tzinfo is None:
            start_dt = start_dt.replace(tzinfo=timezone.utc)
        is_future = start_dt >= now
        if when == "upcoming" and not is_future:
            continue
        if when == "past" and is_future:
            continue
        meta = appt.worklist_meta
        reason = meta.reason if meta else "Clinical visit"
        status = meta.worklist_status if meta else appt.status.value
        clin = _resolve_clinician(appt.practitioner_id)
        channel = _channel(appt.modality)
        visit_id = appt.telehealth_visit_id
        can_join = False
        join_notice: str | None = None
        if channel == "telehealth":
            can_join, join_notice = can_patient_join_telehealth(
                visit_id=visit_id,
                appointment_start=appt.start,
                telehealth_store=telehealth_store,
                now=now,
            )
        items.append(
            MeAppointmentItem(
                appointment_id=appt.appointment_id,
                start=appt.start,
                end=appt.end,
                channel=channel,  # type: ignore[arg-type]
                reason=reason,
                status=str(status),
                practitioner=MePractitionerSummary(
                    id=clin.id,
                    display_name=clin.display_name,
                    specialty=clin.specialty,
                ),
                visit_id=visit_id,
                can_join=can_join,
                join_window_notice=join_notice,
            )
        )
    items.sort(key=lambda x: x.start, reverse=(when == "past"))
    return items
