"""Clinician day worklist assembly (MX-53)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Optional
from zoneinfo import ZoneInfo

from fastapi import HTTPException

from src.medical.pet.service import get_patient_evidence_service
from src.medical.scheduling.models import VisitModality
from src.medical.scheduling.service import SchedulingService
from src.medical.scheduling.worklist_flags import collect_patient_flags
from src.medical.scheduling.worklist_models import (
    WorklistClinician,
    WorklistCounts,
    WorklistItem,
    WorklistPatient,
    WorklistResponse,
)
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.findings_service import get_findings_workflow_service
from src.medical.workflow.principal import MedxWorkflowPrincipal

_CLINICIAN_DIRECTORY = {
    "practitioner-riyadh-1": ("Dr. Layla Al-Harbi", "Internal medicine"),
    "demo-clinician": ("Dr. Demo Clinician", "Family medicine"),
}


def _resolve_clinician(clinician_id: str) -> WorklistClinician:
    name, specialty = _CLINICIAN_DIRECTORY.get(
        clinician_id,
        (f"Clinician {clinician_id}", "General practice"),
    )
    return WorklistClinician(id=clinician_id, display_name=name, specialty=specialty)


def _channel(modality: VisitModality) -> str:
    return "telehealth" if modality == VisitModality.VIRTUAL else "clinic"


def _parse_day_bounds(day: date, timezone: str) -> tuple[str, str]:
    tz = ZoneInfo(timezone)
    start = datetime(day.year, day.month, day.day, 0, 0, 0, tzinfo=tz)
    end = datetime(day.year, day.month, day.day, 23, 59, 59, tzinfo=tz)
    return start.isoformat(), end.isoformat()


def _default_clinician_id(principal: MedxWorkflowPrincipal) -> str:
    return principal.actor_id


def _authorize_clinician_scope(principal: MedxWorkflowPrincipal, clinician_id: str) -> None:
    if clinician_id == principal.actor_id:
        return
    if principal.has_capability(MedxCapability.SCHEDULING_ADMIN) or principal.has_capability(
        MedxCapability.POLICY_ADMIN
    ):
        return
    raise HTTPException(status_code=403, detail="scheduling_clinician_scope_denied")


def build_worklist(
    svc: SchedulingService,
    *,
    principal: MedxWorkflowPrincipal,
    day: date,
    clinician_id: Optional[str] = None,
) -> WorklistResponse:
    cid = (clinician_id or _default_clinician_id(principal)).strip()
    _authorize_clinician_scope(principal, cid)

    schedule = svc._store.list_schedules_for_practitioner(cid)  # noqa: SLF001
    timezone = schedule[0].timezone if schedule else "Asia/Riyadh"
    start_iso, end_iso = _parse_day_bounds(day, timezone)
    appointments = svc._store.list_appointments_for_practitioner_between(  # noqa: SLF001
        cid,
        start_iso=start_iso,
        end_iso=end_iso,
    )

    workflow_repo = None
    evidence_store = None
    try:
        workflow_repo = get_findings_workflow_service()._repo  # noqa: SLF001
        evidence_store = get_patient_evidence_service()._store  # noqa: SLF001
    except Exception:
        workflow_repo = None
        evidence_store = None

    items: list[WorklistItem] = []
    tele = 0
    drafts = 0
    critical = 0
    for appt in appointments:
        meta = appt.worklist_meta
        patient = WorklistPatient(
            id=appt.patient_id,
            display_name=(meta.patient_display_name if meta else appt.patient_id),
            age=int(meta.patient_age if meta else 0),
            sex=str(meta.patient_sex if meta else "U"),
            mrn=str(meta.patient_mrn if meta else f"MRN {appt.patient_id[-7:]}"),
        )
        flags = collect_patient_flags(
            tenant_id=appt.tenant_id,
            patient_id=appt.patient_id,
            scheduling_store=svc._store,  # noqa: SLF001
            workflow_repo=workflow_repo,
            evidence_store=evidence_store,
        )
        for fl in flags:
            if fl.kind == "draft_ready":
                drafts += 1
            if fl.kind == "critical_result":
                critical += 1
        channel = _channel(appt.modality)
        if channel == "telehealth":
            tele += 1
        status = meta.worklist_status if meta else "scheduled"
        visit_id = appt.telehealth_visit_id if channel == "telehealth" else None
        items.append(
            WorklistItem(
                appointment_id=appt.appointment_id,
                start=appt.start,
                patient=patient,
                reason=meta.reason if meta else "Clinical visit",
                channel=channel,  # type: ignore[arg-type]
                status=status,  # type: ignore[arg-type]
                flags=flags,
                visit_id=visit_id,
            )
        )

    return WorklistResponse(
        date=day.isoformat(),
        clinician=_resolve_clinician(cid),
        synthetic=True,
        items=items,
        counts=WorklistCounts(
            total=len(items),
            telehealth=tele,
            drafts_pending=drafts,
            critical_results=critical,
        ),
    )
