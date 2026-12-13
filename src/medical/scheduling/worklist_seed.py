"""Synthetic clinician worklist demo day — 2026-12-13 (MX-53)."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from uuid import uuid4
from zoneinfo import ZoneInfo

from src.medical.pet.principal import MedxPrincipal
from src.medical.pet.service import get_patient_evidence_service
from src.medical.pet.store import ClinicalTime
from src.medical.scheduling.models import (
    AppointmentRecord,
    AppointmentStatus,
    ScheduledVisitType,
    VisitModality,
)
from src.medical.scheduling.service import SchedulingService
from src.medical.scheduling.worklist_models import AppointmentWorklistMeta
from src.medical.workflow.findings_service import get_findings_workflow_service
from src.medical.workflow.synthetic_seed import seed_synthetic_imaging_workflow

DEMO_WORKLIST_DAY = date(2026, 12, 13)
_TENANT = "synthetic-tenant-a"
_PRACTITIONER = "practitioner-riyadh-1"
_TZ = ZoneInfo("Asia/Riyadh")


def _at(hour: int, minute: int) -> str:
    dt = datetime(DEMO_WORKLIST_DAY.year, DEMO_WORKLIST_DAY.month, DEMO_WORKLIST_DAY.day, hour, minute, tzinfo=_TZ)
    end = dt + timedelta(minutes=30)
    return dt.isoformat(), end.isoformat()


_PATIENTS = [
    ("patient-wl-001", "Amina Al-Qahtani", 46, "F", "MRN 0048213", "Diabetes follow-up", "scheduled", VisitModality.IN_PERSON),
    ("patient-wl-002", "Omar Hassan", 62, "M", "MRN 0048214", "Hypertension review", "checked_in", VisitModality.IN_PERSON),
    ("patient-wl-003", "Sara Al-Mutairi", 34, "F", "MRN 0048215", "Prenatal visit", "in_room", VisitModality.IN_PERSON),
    ("patient-wl-004", "Khalid Rahman", 55, "M", "MRN 0048216", "CKD monitoring", "scheduled", VisitModality.VIRTUAL),
    ("patient-wl-005", "Fatima Noor", 29, "F", "MRN 0048217", "Telehealth follow-up", "telehealth_waiting", VisitModality.VIRTUAL),
    ("patient-wl-006", "Youssef Karim", 71, "M", "MRN 0048218", "Anticoagulation clinic", "scheduled", VisitModality.IN_PERSON),
    ("patient-wl-007", "Layla Mansour", 41, "F", "MRN 0048219", "Thyroid labs review", "completed", VisitModality.IN_PERSON),
    ("patient-wl-008", "Hassan Ali", 58, "M", "MRN 0048220", "Virtual diabetes check-in", "scheduled", VisitModality.VIRTUAL),
    ("patient-wl-009", "Nour Ibrahim", 22, "F", "MRN 0048221", "New patient intake", "checked_in", VisitModality.IN_PERSON),
    ("patient-wl-010", "Rami Saleh", 49, "M", "MRN 0048222", "Cardiology follow-up", "cancelled", VisitModality.IN_PERSON),
    ("patient-wl-011", "Dina Farouk", 37, "F", "MRN 0048223", "Medication reconciliation", "scheduled", VisitModality.VIRTUAL),
    ("patient-wl-012", "Ziad Mahmoud", 66, "M", "MRN 0048224", "Pulmonary clinic", "in_room", VisitModality.IN_PERSON),
    ("patient-wl-013", "Huda Saeed", 52, "F", "MRN 0048225", "Oncology surveillance", "scheduled", VisitModality.VIRTUAL),
    ("patient-wl-014", "Majed Faisal", 44, "M", "MRN 0048226", "Precision med consult", "scheduled", VisitModality.IN_PERSON),
]


def _seed_lab_flag(patient_id: str, *, kind: str, label: str, severity: str) -> None:
    evidence = get_patient_evidence_service()
    principal = MedxPrincipal(
        tenant_id=_TENANT,
        actor_id="worklist-seeder",
        allowed_patient_ids=frozenset({"*"}),
    )
    evidence.intake(
        principal,
        patient_id=patient_id,
        source_namespace="synthetic-lab",
        resource_type="Observation",
        upstream_id=f"obs-{patient_id}-k",
        payload={
            "resourceType": "Observation",
            "synthetic": True,
            "code": "K",
            "value": label,
            "medx_result_flag": {"kind": kind, "label": label, "severity": severity},
        },
        upstream_version="v1",
        clinical_time=ClinicalTime(f"{DEMO_WORKLIST_DAY.isoformat()}T07:00:00+03:00", "datetime", False),
    )


def _seed_workflow_draft(patient_id: str) -> None:
    principal = MedxPrincipal(
        tenant_id=_TENANT,
        actor_id="worklist-seeder",
        allowed_patient_ids=frozenset({patient_id, "*"}),
    )
    svc = get_findings_workflow_service()
    try:
        seed_synthetic_imaging_workflow(
            principal=principal,
            patient_id=patient_id,
            evidence_service=svc._evidence,  # noqa: SLF001
            workflow_repo=svc._repo,  # noqa: SLF001
        )
    except Exception:
        return


def _ensure_demo_schedule(svc: SchedulingService) -> None:
    from src.medical.scheduling.seed import seed_demo_schedule

    if svc._store.get_schedule("sched-demo-1") is None:  # noqa: SLF001
        seed_demo_schedule(svc, tenant_id=_TENANT)


def seed_worklist_demo_day(svc: SchedulingService) -> dict[str, int]:
    _ensure_demo_schedule(svc)
    created = 0
    hour = 8
    minute = 30
    for idx, row in enumerate(_PATIENTS):
        pid, name, age, sex, mrn, reason, status, modality = row
        start, end = _at(hour + (idx // 2), minute if idx % 2 == 0 else minute + 15)
        appt_id = f"appt-wl-{uuid4().hex[:10]}"
        meta = AppointmentWorklistMeta(
            reason=reason,
            worklist_status=status,  # type: ignore[arg-type]
            patient_display_name=name,
            patient_age=age,
            patient_sex=sex,
            patient_mrn=mrn,
        )
        appt = AppointmentRecord(
            appointment_id=appt_id,
            tenant_id=_TENANT,
            patient_id=pid,
            practitioner_id=_PRACTITIONER,
            schedule_id="sched-demo-1",
            slot_id=f"slot-wl-{appt_id}",
            status=AppointmentStatus.BOOKED,
            start=start,
            end=end,
            timezone="Asia/Riyadh",
            visit_type=ScheduledVisitType.FOLLOW_UP,
            modality=modality,
            language="en",
            interpreter_needed=False,
            worklist_meta=meta,
        )
        with svc._store._conn() as conn:  # noqa: SLF001
            svc._store.save_appointment(conn, appt)  # noqa: SLF001
        created += 1

    _seed_lab_flag("patient-wl-001", kind="critical_result", label="K+ 6.1 mmol/L", severity="critical")
    _seed_lab_flag("patient-wl-004", kind="critical_result", label="K+ 6.0 mmol/L", severity="critical")
    _seed_lab_flag("patient-wl-007", kind="abnormal_result", label="TSH 8.2 mIU/L", severity="warning")
    _seed_lab_flag("patient-wl-003", kind="pregnancy", label="G2P1 — high-risk note", severity="info")
    _seed_lab_flag("patient-wl-014", kind="precision", label="PGx panel pending review", severity="info")

    for pid in ("patient-wl-002", "patient-wl-006", "patient-wl-011", "patient-wl-012", "patient-wl-013"):
        _seed_workflow_draft(pid)

    svc._store.save_interaction_cache(  # noqa: SLF001
        patient_id="patient-wl-006",
        findings=[
            {"severity": "major", "label": "Warfarin + aspirin — bleeding risk"},
        ],
    )
    svc._store.save_interaction_cache(
        patient_id="patient-wl-011",
        findings=[
            {"severity": "caution", "label": "Sertraline + tramadol interaction (cached)"},
        ],
    )

    return {"appointments": created, "demo_date": DEMO_WORKLIST_DAY.isoformat()}
