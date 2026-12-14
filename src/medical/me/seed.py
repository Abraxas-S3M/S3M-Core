"""Synthetic /me demo bundle for the workflow demo patient (MX-54)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict
from uuid import uuid4
from zoneinfo import ZoneInfo

from src.medical.me.store import PatientMeStore, get_patient_me_store
from src.medical.scheduling.models import (
    AppointmentRecord,
    AppointmentStatus,
    ScheduledVisitType,
    VisitModality,
)
from src.medical.scheduling.worklist_models import AppointmentWorklistMeta
from src.medical.scheduling.service import SchedulingService
from src.medical.scheduling.seed import seed_demo_schedule

_TENANT = "synthetic-tenant-a"
_PRACTITIONER = "demo-clinician"
_TZ = ZoneInfo("Asia/Riyadh")


def seed_me_demo_data(
    *,
    patient_id: str,
    tenant_id: str = _TENANT,
    scheduling: SchedulingService | None = None,
    store: PatientMeStore | None = None,
) -> Dict[str, Any]:
    """Attach patient-visible released rows, medications, and a near-term telehealth appointment."""
    svc = scheduling
    me_store = store or get_patient_me_store()
    if svc is None:
        from src.medical.scheduling.service import get_scheduling_service

        svc = get_scheduling_service()

    if svc._store.get_schedule("sched-demo-1") is None:  # noqa: SLF001
        seed_demo_schedule(svc, tenant_id=tenant_id)

    now = datetime.now(timezone.utc)
    tele_start = (now + timedelta(minutes=30)).astimezone(_TZ)
    tele_end = tele_start + timedelta(minutes=30)
    appt_id = f"appt-me-demo-{uuid4().hex[:8]}"
    meta = AppointmentWorklistMeta(
        reason="Synthetic telehealth diabetes check-in",
        worklist_status="telehealth_waiting",
        patient_display_name=f"SYNTHETIC Demo {patient_id[-6:]}",
        patient_age=52,
        patient_sex="F",
        patient_mrn=f"MRN {patient_id[-6:]}",
    )
    appt = AppointmentRecord(
        appointment_id=appt_id,
        tenant_id=tenant_id,
        patient_id=patient_id,
        practitioner_id=_PRACTITIONER,
        schedule_id="sched-demo-1",
        slot_id=f"slot-me-{appt_id}",
        status=AppointmentStatus.BOOKED,
        start=tele_start.isoformat(),
        end=tele_end.isoformat(),
        timezone="Asia/Riyadh",
        visit_type=ScheduledVisitType.FOLLOW_UP,
        modality=VisitModality.VIRTUAL,
        language="en",
        interpreter_needed=False,
        worklist_meta=meta,
    )
    with svc._store._conn() as conn:  # noqa: SLF001
        svc._store.save_appointment(conn, appt)  # noqa: SLF001
    appt = svc._attach_telehealth_visit(appt)

    clinic_start = (now - timedelta(days=14)).astimezone(_TZ)
    clinic_end = clinic_start + timedelta(minutes=30)
    past_id = f"appt-me-past-{uuid4().hex[:6]}"
    past_meta = AppointmentWorklistMeta(
        reason="Pulmonary nodule follow-up (synthetic)",
        worklist_status="completed",
        patient_display_name=meta.patient_display_name,
        patient_age=52,
        patient_sex="F",
        patient_mrn=meta.patient_mrn,
    )
    past = AppointmentRecord(
        appointment_id=past_id,
        tenant_id=tenant_id,
        patient_id=patient_id,
        practitioner_id="care-team-radiologist",
        schedule_id="sched-demo-1",
        slot_id=f"slot-me-{past_id}",
        status=AppointmentStatus.BOOKED,
        start=clinic_start.isoformat(),
        end=clinic_end.isoformat(),
        timezone="Asia/Riyadh",
        visit_type=ScheduledVisitType.SPECIALTY,
        modality=VisitModality.IN_PERSON,
        language="en",
        interpreter_needed=False,
        worklist_meta=past_meta,
    )
    with svc._store._conn() as conn:  # noqa: SLF001
        svc._store.save_appointment(conn, past)  # noqa: SLF001

    released_at = (now - timedelta(days=7)).replace(microsecond=0).isoformat()
    pid_suffix = patient_id.replace("-", "")[-8:]
    me_store.replace_released_for_patient(
        tenant_id=tenant_id,
        patient_id=patient_id,
        items=[
            {
                "item_id": f"me-rel-report-{pid_suffix}",
                "kind": "health_report",
                "title": "SYNTHETIC CT chest follow-up summary",
                "released_at": released_at,
                "locale": "en",
                "summary": "Released imaging summary for synthetic rehearsal only.",
            },
            {
                "item_id": f"me-rel-avs-{pid_suffix}",
                "kind": "after_visit_summary",
                "title": "After-visit instructions (synthetic)",
                "released_at": released_at,
                "locale": "en",
                "summary": "Continue surveillance per clinician plan — not a decision.",
            },
        ],
    )
    me_store.replace_medications_for_patient(
        tenant_id=tenant_id,
        patient_id=patient_id,
        lines=[
            {
                "line_id": f"med-me-metformin-{pid_suffix}",
                "display_name": "Metformin 500 MG Oral Tablet",
                "dose_text": "500 mg twice daily",
                "status": "active",
                "source": "ehr",
                "is_clinical_decision": False,
            },
            {
                "line_id": f"med-me-vitd-draft-{pid_suffix}",
                "display_name": "Vitamin D3 1000 IU (unreconciled)",
                "dose_text": "1 tablet daily",
                "status": "draft",
                "source": "pharmacy",
                "is_clinical_decision": False,
            },
        ],
    )
    return {
        "synthetic": True,
        "patient_id": patient_id,
        "upcoming_appointment_id": appt.appointment_id,
        "telehealth_visit_id": appt.telehealth_visit_id,
        "past_appointment_id": past_id,
    }
