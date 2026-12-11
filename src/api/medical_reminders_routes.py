"""MEDX reminder scheduler API — synthetic patients only."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from src.medical.flags import medx_api_enabled
from src.medical.platform_hooks import schedule_notification
from src.medical.reminders.consent import record_channel_consent
from src.medical.reminders.models import RoutineWindowPreference
from src.medical.reminders.seed import seed_synthetic_reminder_templates
from src.medical.reminders.service import get_reminder_engine, reset_reminder_engine_cache
from src.medical.reminders.authz import require_clinician_or_demo, require_patient_self
from src.medical.workflow.dependencies import get_medx_workflow_fixture_principal
from src.medical.workflow.principal import MedxWorkflowPrincipal

reminders_router = APIRouter(prefix="/reminders", tags=["MEDX Reminders"])
router = reminders_router  # MX-03 convention: every medical_*_routes.py exports `router`


def _ensure_api_enabled() -> None:
    if not medx_api_enabled():
        raise HTTPException(status_code=503, detail="MEDX API disabled")


class RoutineWindowRequest(BaseModel):
    patient_id: str
    label: str
    timezone: str = "UTC"
    window_start: str = Field(description="Local HH:MM")
    window_end: str = Field(description="Local HH:MM")
    shift_policy: str = "defer_until_after"


class ScheduleReminderRequest(BaseModel):
    patient_id: str
    reminder_kind: str
    template_key: str
    timezone: str = "UTC"
    rrule: Optional[str] = None
    fire_at: Optional[str] = None
    channels: List[str] = Field(default_factory=lambda: ["in_app"])
    quiet_hours: Optional[List[str]] = None
    language: str = "en"
    linked_resource: Dict[str, str] = Field(default_factory=dict)
    critical: bool = False
    escalation_team_id: Optional[str] = None


class ConsentRequest(BaseModel):
    patient_id: str
    category: str = "reminder_delivery"
    purpose: str = "routine_care_reminders"
    channels: List[str]


@reminders_router.post("/demo/seed")
async def seed_reminders_demo(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_api_enabled()
    require_clinician_or_demo(principal)
    engine = get_reminder_engine()
    ids = seed_synthetic_reminder_templates(engine)
    return {"synthetic": True, "template_ids": ids}


@reminders_router.post("/demo/reset")
async def reset_reminders_demo(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_api_enabled()
    require_clinician_or_demo(principal)
    reset_reminder_engine_cache()
    from src.medical.reminders.consent import reset_consent_for_tests

    reset_consent_for_tests()
    return {"reset": True}


@reminders_router.post("/routine-windows")
async def save_routine_window(
    req: RoutineWindowRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_api_enabled()
    require_patient_self(principal, req.patient_id)
    from uuid import uuid4

    pref = RoutineWindowPreference(
        preference_id=f"rw-{uuid4().hex[:10]}",
        patient_id=req.patient_id,
        label=req.label,
        timezone=req.timezone,
        window_start=req.window_start,
        window_end=req.window_end,
        shift_policy=req.shift_policy,
    )
    get_reminder_engine().set_routine_preference(pref)
    return {"preference": pref.to_dict()}


@reminders_router.post("/schedule")
async def schedule_reminder(
    req: ScheduleReminderRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_api_enabled()
    require_clinician_or_demo(principal)
    qh = None
    if req.quiet_hours and len(req.quiet_hours) == 2:
        qh = (req.quiet_hours[0], req.quiet_hours[1])
    ref = schedule_notification(
        patient_id=req.patient_id,
        reminder_kind=req.reminder_kind,
        template_key=req.template_key,
        timezone=req.timezone,
        rrule=req.rrule,
        fire_at=req.fire_at,
        channels=req.channels,
        quiet_hours=qh,
        language=req.language,
        linked_resource=req.linked_resource,
        critical=req.critical,
        escalation_team_id=req.escalation_team_id,
    )
    return {"rule_id": ref.rule_id, "patient_id": ref.patient_id, "synthetic": True}


@reminders_router.post("/consent")
async def grant_channel_consent(
    req: ConsentRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_api_enabled()
    require_patient_self(principal, req.patient_id)
    grant = record_channel_consent(
        patient_id=req.patient_id,
        category=req.category,
        purpose=req.purpose,
        channels=tuple(req.channels),
        granted_at=get_reminder_engine()._now_iso(),  # noqa: SLF001 — synthetic demo
    )
    return {"grant": grant.__dict__}


@reminders_router.post("/run-due")
async def run_due_reminders(
    as_of: Optional[str] = None,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_api_enabled()
    require_clinician_or_demo(principal)
    return get_reminder_engine().run_due(as_of=as_of)


@reminders_router.get("/in-app/{patient_id}")
async def list_in_app_deliveries(
    patient_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_api_enabled()
    require_patient_self(principal, patient_id)
    items = get_reminder_engine().in_app_adapter.list_for_patient(patient_id)
    return {"patient_id": patient_id, "deliveries": items}
