"""MEDX model monitoring and AI change-control API (MX-45)."""

from __future__ import annotations

from typing import Any, Dict, List

from fastapi import APIRouter, Depends, HTTPException

from src.medical.ai_change_control.models import ChangeRequestCreate, ChangeRequestView
from src.medical.ai_change_control.service import get_ai_change_control_service
from src.medical.ai_oversight.store import AiOversightStore
from src.medical.flags import medx_api_enabled
from src.medical.model_monitoring.authz import (
    require_model_monitoring_admin,
    require_model_monitoring_reader,
)
from src.medical.model_monitoring.models import (
    ClinicianFeedbackRequest,
    ModelMonitoringHealthResponse,
    MonitoringDashboardResponse,
    ReenableRouteRequest,
)
from src.medical.model_monitoring.service import get_model_monitoring_service
from src.medical.workflow.dependencies import get_medx_workflow_fixture_principal
from src.medical.workflow.principal import MedxWorkflowPrincipal

model_monitoring_router = APIRouter(prefix="/api/medical/model_monitoring", tags=["MEDX Model Monitoring"])
router = model_monitoring_router


def _ensure_enabled() -> None:
    if not medx_api_enabled():
        raise HTTPException(status_code=503, detail="MEDX API disabled by S3M_MEDX_API_ENABLED")


@router.get("/health", response_model=ModelMonitoringHealthResponse)
async def model_monitoring_health(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> ModelMonitoringHealthResponse:
    _ensure_enabled()
    require_model_monitoring_reader(principal)
    return get_model_monitoring_service().health(principal=principal)


@router.get("/dashboard", response_model=MonitoringDashboardResponse)
async def model_monitoring_dashboard(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> MonitoringDashboardResponse:
    _ensure_enabled()
    require_model_monitoring_reader(principal)
    return get_model_monitoring_service().dashboard(principal=principal)


@router.post("/feedback")
async def model_monitoring_feedback(
    body: ClinicianFeedbackRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, str]:
    _ensure_enabled()
    require_model_monitoring_reader(principal)
    return get_model_monitoring_service().record_feedback(principal=principal, body=body)


@router.post("/routes/{model_id}/reenable")
async def model_monitoring_reenable_route(
    model_id: str,
    body: ReenableRouteRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_enabled()
    require_model_monitoring_admin(principal)
    state = get_model_monitoring_service().reenable_route(principal=principal, model_id=model_id, body=body)
    return state.model_dump()


@router.get("/oversight/patient/{patient_ref}")
async def oversight_for_patient(
    patient_ref: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> List[Dict[str, Any]]:
    _ensure_enabled()
    require_model_monitoring_reader(principal)
    return AiOversightStore().list_for_patient(patient_ref)


@router.get("/oversight/model/{model_id}")
async def oversight_for_model(
    model_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> List[Dict[str, Any]]:
    _ensure_enabled()
    require_model_monitoring_reader(principal)
    return AiOversightStore().list_for_model(model_id)


@router.post("/change-requests", response_model=ChangeRequestView)
async def propose_change_request(
    body: ChangeRequestCreate,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> ChangeRequestView:
    _ensure_enabled()
    require_model_monitoring_admin(principal)
    return get_ai_change_control_service().propose(principal=principal, body=body)


@router.post("/change-requests/{change_id}/evaluate", response_model=ChangeRequestView)
async def evaluate_change_request(
    change_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> ChangeRequestView:
    _ensure_enabled()
    require_model_monitoring_admin(principal)
    return get_ai_change_control_service().run_evaluation(principal=principal, change_id=change_id)


@router.post("/change-requests/{change_id}/approve", response_model=ChangeRequestView)
async def approve_change_request(
    change_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> ChangeRequestView:
    _ensure_enabled()
    require_model_monitoring_admin(principal)
    return get_ai_change_control_service().approve(principal=principal, change_id=change_id)


@router.post("/change-requests/{change_id}/apply", response_model=ChangeRequestView)
async def apply_change_request(
    change_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> ChangeRequestView:
    _ensure_enabled()
    require_model_monitoring_admin(principal)
    return get_ai_change_control_service().apply(principal=principal, change_id=change_id)
