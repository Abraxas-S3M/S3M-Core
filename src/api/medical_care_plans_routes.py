"""MEDX condition care plans API — synthetic patients only."""

from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException

from src.medical.care_plans.authz import require_care_plan_clinician, require_care_plan_patient_scope
from src.medical.care_plans.models import CarePlanListResponse, CarePlanRecord, InstantiateCarePlanRequest
from src.medical.care_plans.service import get_care_plans_service, reset_care_plans_service_cache
from src.medical.flags import medx_api_enabled
from src.medical.workflow.dependencies import get_medx_workflow_fixture_principal
from src.medical.workflow.principal import MedxWorkflowPrincipal

care_plans_router = APIRouter(prefix="/care-plans", tags=["MEDX Care Plans"])
router = care_plans_router


def _ensure_api_enabled() -> None:
    if not medx_api_enabled():
        raise HTTPException(status_code=503, detail="MEDX API disabled")


@care_plans_router.get("/templates")
async def list_care_plan_templates(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_api_enabled()
    require_care_plan_clinician(principal)
    items = get_care_plans_service().list_templates(principal=principal)
    return {"synthetic": True, "templates": items}


@care_plans_router.get("/patient/{patient_id}", response_model=CarePlanListResponse)
async def list_patient_care_plans(
    patient_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> CarePlanListResponse:
    _ensure_api_enabled()
    require_care_plan_patient_scope(principal, patient_id)
    plans = get_care_plans_service().list_patient_plans(principal=principal, patient_id=patient_id)
    return CarePlanListResponse(patient_id=patient_id, care_plans=plans)


@care_plans_router.post("/instantiate", response_model=CarePlanRecord)
async def instantiate_care_plan(
    req: InstantiateCarePlanRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> CarePlanRecord:
    _ensure_api_enabled()
    require_care_plan_clinician(principal)
    try:
        return get_care_plans_service().instantiate(
            principal=principal,
            req=req,
            patient_id=req.patient_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@care_plans_router.get("/{care_plan_id}/fhir")
async def care_plan_fhir_bundle(
    care_plan_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_api_enabled()
    require_care_plan_clinician(principal)
    record = get_care_plans_service().get_care_plan(principal=principal, care_plan_id=care_plan_id)
    if record is None:
        raise HTTPException(status_code=404, detail="care_plan_not_found")
    bundle = record.to_fhir_bundle_entry()
    return {"synthetic": True, **bundle}


@care_plans_router.post("/demo/reset")
async def reset_care_plans_demo(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, str]:
    _ensure_api_enabled()
    require_care_plan_clinician(principal)
    reset_care_plans_service_cache()
    return {"reset": "true"}
