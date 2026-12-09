"""MEDX workflow routes — default-off; fixture auth only on /workflow/demo/*."""

from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from src.medical.workflow.dependencies import get_medx_workflow_fixture_principal, get_medx_workflow_principal
from src.medical.workflow.principal import MedxWorkflowPrincipal
from src.api.medical_workflow_demo_routes import demo_router
from src.medical.workflow.service import (
    build_authorized_patient_360,
    import_gate_stub,
    review_queue_stub,
    workflow_status_payload,
)

workflow_router = APIRouter(prefix="/workflow", tags=["MEDX Workflow"])
workflow_router.include_router(demo_router)


class WorkflowPatient360Request(BaseModel):
    seed: int = Field(default=42, ge=0, le=10_000_000)
  # Ignored for authorization — cannot broaden tenant, role, or patient scope.
    role: Optional[str] = Field(default=None, max_length=64)
    tenant_id: Optional[str] = Field(default=None, max_length=128)
    patient_id: Optional[str] = Field(default=None, max_length=128)


@workflow_router.get("/status")
async def medx_workflow_status(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    return workflow_status_payload(principal=principal)


@workflow_router.post("/patient360")
async def medx_workflow_patient_360(
    req: WorkflowPatient360Request,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    return build_authorized_patient_360(principal=principal, seed=req.seed)


@workflow_router.get("/demo/patient360")
async def medx_workflow_demo_patient_360(
    seed: int = 42,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    return build_authorized_patient_360(principal=principal, seed=seed)


@workflow_router.get("/review/queue")
async def medx_workflow_review_queue(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    return review_queue_stub(principal=principal)


@workflow_router.post("/import/gate")
async def medx_workflow_import_gate(
    source_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    return import_gate_stub(principal=principal, source_id=source_id)