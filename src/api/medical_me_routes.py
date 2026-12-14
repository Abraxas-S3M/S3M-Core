"""Patient self-service /me API — verified binding only (MX-54)."""

from __future__ import annotations

from typing import Any, Dict, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from src.medical.flags import medx_api_enabled
from src.medical.me.models import (
    MeAppointmentsResponse,
    MeMedicationsResponse,
    MeProfileResponse,
    MeReleasedResponse,
)
from src.medical.me.seed import seed_me_demo_data
from src.medical.me.service import get_patient_me_service
from src.medical.me.store import clear_patient_me_store_cache
from src.medical.patient_companion.binding import resolve_verified_binding
from src.medical.scheduling.service import get_scheduling_service
from src.medical.workflow.dependencies import get_medx_workflow_fixture_principal
from src.medical.workflow.principal import MedxWorkflowPrincipal

me_router = APIRouter(prefix="/me", tags=["MEDX Patient Self-Service"])


def _ensure_api_enabled() -> None:
    if not medx_api_enabled():
        raise HTTPException(status_code=503, detail="MEDX API disabled")


@me_router.get("", response_model=MeProfileResponse)
async def me_profile(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> MeProfileResponse:
    _ensure_api_enabled()
    return get_patient_me_service().profile(principal)


@me_router.get("/appointments", response_model=MeAppointmentsResponse)
async def me_appointments(
    when: Literal["upcoming", "past"] = Query("upcoming"),
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> MeAppointmentsResponse:
    _ensure_api_enabled()
    return get_patient_me_service().appointments(principal, when=when)


@me_router.get("/released", response_model=MeReleasedResponse)
async def me_released(
    kind: Optional[str] = Query(None, min_length=1, max_length=64),
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> MeReleasedResponse:
    _ensure_api_enabled()
    return get_patient_me_service().released(principal, kind=kind)


@me_router.get("/medications", response_model=MeMedicationsResponse)
async def me_medications(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> MeMedicationsResponse:
    _ensure_api_enabled()
    return get_patient_me_service().medications(principal)


@me_router.post("/demo/seed")
async def me_demo_seed(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    """Seed synthetic /me rows for the actor's verified patient (demo rehearsal)."""
    _ensure_api_enabled()
    binding = resolve_verified_binding(principal)
    return seed_me_demo_data(patient_id=binding.patient_id, tenant_id=binding.tenant_id)


@me_router.post("/demo/reset")
async def me_demo_reset(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_api_enabled()
    resolve_verified_binding(principal)
    clear_patient_me_store_cache()
    get_scheduling_service()
    return {"reset": True, "synthetic": True}
