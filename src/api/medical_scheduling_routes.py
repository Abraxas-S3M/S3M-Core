"""MEDX scheduling API — self-scheduling, care-team slots, and waitlists (synthetic)."""

from __future__ import annotations

from datetime import date
from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from src.medical.flags import medx_api_enabled
from src.medical.scheduling.authz import require_scheduling_book, require_scheduling_reader
from src.medical.scheduling.booking_rules import BookingRuleViolation
from src.medical.scheduling.models import (
    AvailabilityTemplate,
    BookingRequirements,
    ScheduleRecord,
    SchedulingHealthResponse,
)
from src.medical.scheduling.seed import seed_demo_schedule
from src.medical.scheduling.worklist import build_worklist
from src.medical.scheduling.worklist_models import WorklistResponse
from src.medical.scheduling.worklist_seed import seed_worklist_demo_day
from src.medical.identity.dependencies import get_medx_principal_strict
from src.medical.scheduling.service import (
    DoubleBookingError,
    SchedulingService,
    get_scheduling_service,
    reset_scheduling_service_cache,
)
from src.medical.workflow.dependencies import get_medx_workflow_fixture_principal
from src.medical.workflow.principal import MedxWorkflowPrincipal

scheduling_router = APIRouter(prefix="/scheduling", tags=["MEDX Scheduling"])
router = scheduling_router


def _ensure_api_enabled() -> None:
    if not medx_api_enabled():
        raise HTTPException(status_code=503, detail="MEDX API disabled")


def _svc() -> SchedulingService:
    return get_scheduling_service()


@scheduling_router.get("/health", response_model=SchedulingHealthResponse)
async def scheduling_health(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> SchedulingHealthResponse:
    _ensure_api_enabled()
    require_scheduling_reader(principal)
    return SchedulingHealthResponse()


@scheduling_router.post("/demo/seed")
async def seed_scheduling_demo(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_api_enabled()
    require_scheduling_reader(principal)
    svc = _svc()
    ids = seed_demo_schedule(svc)
    worklist_stats = seed_worklist_demo_day(svc)
    return {"synthetic": True, **ids, **worklist_stats}


@scheduling_router.post("/demo/reset")
async def reset_scheduling_demo(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_api_enabled()
    require_scheduling_reader(principal)
    reset_scheduling_service_cache()
    _svc().fhir_outbox.clear()
    return {"reset": True}


class CreateScheduleRequest(BaseModel):
    schedule_id: str = Field(..., min_length=1, max_length=128)
    tenant_id: str = Field(..., min_length=1, max_length=128)
    practitioner_id: str = Field(..., min_length=1, max_length=128)
    timezone: str = "UTC"
    service_category: str = "outpatient"


@scheduling_router.post("/schedules")
async def create_schedule(
    body: CreateScheduleRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_api_enabled()
    require_scheduling_reader(principal)
    record = ScheduleRecord(**body.model_dump())
    saved = _svc().create_schedule(record)
    return saved.model_dump()


class TemplateRequest(BaseModel):
    template: AvailabilityTemplate


@scheduling_router.post("/templates")
async def register_template(
    body: TemplateRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_api_enabled()
    require_scheduling_reader(principal)
    try:
        saved = _svc().register_template(body.template)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return saved.model_dump()


class MaterializeRequest(BaseModel):
    schedule_id: str
    range_start: date
    range_end: date


@scheduling_router.post("/slots/materialize")
async def materialize_slots(
    body: MaterializeRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_api_enabled()
    require_scheduling_reader(principal)
    try:
        return _svc().materialize_slots(
            body.schedule_id,
            range_start=body.range_start,
            range_end=body.range_end,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


class ListSlotsRequest(BaseModel):
    schedule_id: str
    requirements: BookingRequirements
    start_after: str = ""


@scheduling_router.post("/slots/search")
async def search_slots(
    body: ListSlotsRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_api_enabled()
    require_scheduling_reader(principal)
    slots = _svc().list_available_slots(
        body.schedule_id,
        body.requirements,
        start_after=body.start_after,
    )
    return {"slots": [s.model_dump() for s in slots]}


class BookRequest(BaseModel):
    tenant_id: str
    patient_id: str
    slot_id: str
    requirements: BookingRequirements


@scheduling_router.post("/appointments/book")
async def book_appointment(
    body: BookRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_api_enabled()
    require_scheduling_book(principal, patient_id=body.patient_id)
    try:
        appt = _svc().book_appointment(**body.model_dump())
    except BookingRuleViolation as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except DoubleBookingError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return appt.model_dump()


@scheduling_router.post("/appointments/{appointment_id}/cancel")
async def cancel_appointment(
    appointment_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_api_enabled()
    require_scheduling_reader(principal)
    try:
        return _svc().cancel_appointment(appointment_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


class WaitlistRequest(BaseModel):
    tenant_id: str
    patient_id: str
    schedule_id: str
    requirements: BookingRequirements


@scheduling_router.post("/waitlist")
async def join_waitlist(
    body: WaitlistRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_api_enabled()
    require_scheduling_book(principal, patient_id=body.patient_id)
    try:
        entry = _svc().join_waitlist(**body.model_dump())
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return entry.model_dump()


@scheduling_router.post("/waitlist/{entry_id}/accept")
async def accept_waitlist_offer(
    entry_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_api_enabled()
    require_scheduling_reader(principal)
    try:
        appt = _svc().accept_waitlist_offer(entry_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except DoubleBookingError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return appt.model_dump()


@scheduling_router.get("/appointments/{appointment_id}")
async def get_appointment(
    appointment_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_api_enabled()
    require_scheduling_reader(principal)
    appt = _svc()._store.get_appointment(appointment_id)  # noqa: SLF001
    if appt is None:
        raise HTTPException(status_code=404, detail="appointment_not_found")
    return appt.model_dump()


@scheduling_router.get("/worklist", response_model=WorklistResponse)
async def scheduling_worklist(
    worklist_date: date = Query(..., alias="date"),
    clinician_id: str | None = None,
    principal: MedxWorkflowPrincipal = Depends(get_medx_principal_strict),
) -> WorklistResponse:
    _ensure_api_enabled()
    require_scheduling_reader(principal)
    return build_worklist(_svc(), principal=principal, day=worklist_date, clinician_id=clinician_id)


@scheduling_router.get("/fhir/outbox")
async def fhir_sync_outbox(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_api_enabled()
    require_scheduling_reader(principal)
    from src.medical.scheduling.fhir_sync import should_sync_to_fhir_backend

    return {
        "pending": _svc().fhir_outbox.list_pending(),
        "sync_enabled": should_sync_to_fhir_backend(),
    }
