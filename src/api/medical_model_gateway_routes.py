"""Admin-only MEDX model gateway observability routes."""

from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException

from src.medical.flags import medx_api_enabled, medx_workflow_enabled
from src.medical.model_gateway.service import get_medx_model_gateway_service
from src.medical.workflow.dependencies import get_medx_workflow_principal
from src.medical.workflow.principal import MedxWorkflowPrincipal

model_gateway_router = APIRouter(prefix="/medx/v1/model-gateway", tags=["MEDX Model Gateway"])
router = model_gateway_router


def _ensure_enabled() -> None:
    if not medx_api_enabled():
        raise HTTPException(status_code=503, detail="MEDX API disabled by S3M_MEDX_API_ENABLED")
    if not medx_workflow_enabled():
        raise HTTPException(status_code=503, detail="MEDX workflow disabled by S3M_MEDX_WORKFLOW_ENABLED")


@model_gateway_router.get("/providers")
async def list_model_gateway_providers(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    _ensure_enabled()
    return get_medx_model_gateway_service().list_providers(principal=principal)


@model_gateway_router.get("/decisions/{request_id}")
async def get_model_gateway_decision(
    request_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    _ensure_enabled()
    return get_medx_model_gateway_service().get_decision_audit(principal=principal, request_id=request_id)
# MX-03 convention export
router = model_gateway_router
