"""MEDX data lifecycle API — inventory, retention, legal hold, erasure (MX-44)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from src.medical.lifecycle.retention import PurgeCandidate
from src.medical.lifecycle.service import LifecycleService, get_lifecycle_service
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.dependencies import get_medx_workflow_fixture_principal
from src.medical.workflow.principal import MedxWorkflowPrincipal

router = APIRouter(prefix="/api/medical/lifecycle", tags=["MEDX Data Lifecycle"])

_DRAFT = "DRAFT — clinician review required"


class LegalHoldRequest(BaseModel):
    tenant_id: str = Field(min_length=1)
    reason: str = Field(min_length=1)
    patient_id: Optional[str] = None
    case_id: Optional[str] = None


class ErasureSubmitRequest(BaseModel):
    tenant_id: str = Field(min_length=1)
    patient_id: str = Field(min_length=1)


class PurgeDryRunRequest(BaseModel):
    store_id: str
    candidates: List[Dict[str, Any]] = Field(default_factory=list)


class ExportLabelRequest(BaseModel):
    resource: Dict[str, Any]
    patient_ref: str
    categories: List[str] = Field(default_factory=list)


def _require_admin(principal: MedxWorkflowPrincipal) -> None:
    if not principal.has_capability(MedxCapability.POLICY_ADMIN):
        raise HTTPException(status_code=403, detail="MEDX policy_admin capability required")


@router.get("/health")
async def lifecycle_health(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ = principal
    return {"status": "ok", "domain": "lifecycle", "draft_notice": _DRAFT}


@router.get("/inventory/status")
async def inventory_status(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
    svc: LifecycleService = Depends(get_lifecycle_service),
) -> Dict[str, Any]:
    _require_admin(principal)
    return svc.inventory_status()


@router.post("/legal-hold")
async def place_legal_hold(
    body: LegalHoldRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
    svc: LifecycleService = Depends(get_lifecycle_service),
) -> Dict[str, Any]:
    _require_admin(principal)
    return svc.place_legal_hold(
        tenant_id=body.tenant_id,
        reason=body.reason,
        patient_id=body.patient_id,
        case_id=body.case_id,
        actor_id=principal.actor_id,
    )


@router.delete("/legal-hold/{hold_id}")
async def release_legal_hold(
    hold_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
    svc: LifecycleService = Depends(get_lifecycle_service),
) -> Dict[str, Any]:
    _require_admin(principal)
    try:
        return svc.release_legal_hold(hold_id, actor_id=principal.actor_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="hold_not_found") from None


@router.post("/erasure")
async def submit_erasure(
    body: ErasureSubmitRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
    svc: LifecycleService = Depends(get_lifecycle_service),
) -> Dict[str, Any]:
    _require_admin(principal)
    return svc.submit_erasure(
        tenant_id=body.tenant_id,
        patient_id=body.patient_id,
        requested_by=principal.actor_id,
    )


@router.post("/erasure/{request_id}/resolve")
async def resolve_erasure(
    request_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
    svc: LifecycleService = Depends(get_lifecycle_service),
) -> Dict[str, Any]:
    _require_admin(principal)
    try:
        return svc.resolve_erasure(request_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="erasure_not_found") from None


@router.post("/retention/dry-run")
async def retention_dry_run(
    body: PurgeDryRunRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
    svc: LifecycleService = Depends(get_lifecycle_service),
) -> Dict[str, Any]:
    _require_admin(principal)
    candidates = [
        PurgeCandidate(
            store_id=body.store_id,
            record_id=str(c.get("record_id") or ""),
            tenant_id=c.get("tenant_id"),
            patient_id=c.get("patient_id"),
            reason=str(c.get("reason") or "retention_eligible"),
        )
        for c in body.candidates
    ]
    return svc.retention_dry_run(body.store_id, candidates)


@router.post("/export/label")
async def export_with_labels(
    body: ExportLabelRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
    svc: LifecycleService = Depends(get_lifecycle_service),
) -> Dict[str, Any]:
    try:
        labeled = svc.export_resource_with_labels(
            body.resource,
            principal=principal,
            patient_ref=body.patient_ref,
            categories=body.categories,
        )
    except PermissionError:
        raise HTTPException(status_code=403, detail="consent_denied_for_export") from None
    return {"resource": labeled, "draft_notice": _DRAFT}
