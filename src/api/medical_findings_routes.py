"""MEDX durable findings routes — header-derived MedxPrincipal (profile store)."""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Header, HTTPException, Query

from src.api.medx_workflow_models import FindingReviewRequest, WorkflowSeedRequest
from src.medical.flags import medx_api_enabled
from src.medical.pet.errors import (
    MedxPetConflictError,
    MedxPetForbiddenError,
    MedxPetNotFoundError,
    MedxPetStaleWriteError,
)
from src.medical.pet.principal import MedxPrincipal
from src.medical.workflow.findings_service import get_findings_workflow_service

LOGGER = logging.getLogger(__name__)

findings_router = APIRouter(tags=["MEDX Findings"])


def _ensure_api_enabled() -> None:
    if not medx_api_enabled():
        raise HTTPException(status_code=503, detail="MEDX API disabled by S3M_MEDX_API_ENABLED")


def _principal_from_headers(
    tenant_id: Optional[str],
    actor_id: Optional[str],
    patient_scope: Optional[str],
) -> MedxPrincipal:
    try:
        return MedxPrincipal.from_headers(
            tenant_id=tenant_id,
            actor_id=actor_id,
            patient_scope=patient_scope,
        )
    except MedxPetForbiddenError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


def _map_repo_error(exc: Exception) -> HTTPException:
    if isinstance(exc, MedxPetNotFoundError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, MedxPetForbiddenError):
        return HTTPException(status_code=403, detail=str(exc))
    if isinstance(exc, MedxPetStaleWriteError):
        return HTTPException(status_code=409, detail={"code": exc.code, "message": str(exc)})
    if isinstance(exc, MedxPetConflictError):
        return HTTPException(status_code=409, detail={"code": exc.code, "message": str(exc)})
    return HTTPException(status_code=500, detail=str(exc))


@findings_router.post("/seed-demo")
async def workflow_seed_demo(
    req: WorkflowSeedRequest,
    x_medx_tenant_id: Optional[str] = Header(default=None, alias="X-Medx-Tenant-Id"),
    x_medx_actor_id: Optional[str] = Header(default=None, alias="X-Medx-Actor-Id"),
    x_medx_patient_scope: Optional[str] = Header(default=None, alias="X-Medx-Patient-Scope"),
) -> Dict[str, Any]:
    _ensure_api_enabled()
    principal = _principal_from_headers(x_medx_tenant_id, x_medx_actor_id, x_medx_patient_scope)
    service = get_findings_workflow_service()
    try:
        return await asyncio.to_thread(service.seed_demo, principal, patient_id=req.patient_id)
    except Exception as exc:
        LOGGER.debug("workflow seed failed", exc_info=True)
        raise _map_repo_error(exc) from exc


@findings_router.get("/findings")
async def workflow_list_findings(
    patient_id: str = Query(..., min_length=1),
    x_medx_tenant_id: Optional[str] = Header(default=None, alias="X-Medx-Tenant-Id"),
    x_medx_actor_id: Optional[str] = Header(default=None, alias="X-Medx-Actor-Id"),
    x_medx_patient_scope: Optional[str] = Header(default=None, alias="X-Medx-Patient-Scope"),
) -> List[Dict[str, Any]]:
    _ensure_api_enabled()
    principal = _principal_from_headers(x_medx_tenant_id, x_medx_actor_id, x_medx_patient_scope)
    service = get_findings_workflow_service()
    try:
        return await asyncio.to_thread(service.list_findings, principal, patient_id=patient_id)
    except Exception as exc:
        raise _map_repo_error(exc) from exc


@findings_router.get("/findings/{finding_id}")
async def workflow_finding_detail(
    finding_id: str,
    at_revision_id: Optional[str] = Query(default=None),
    x_medx_tenant_id: Optional[str] = Header(default=None, alias="X-Medx-Tenant-Id"),
    x_medx_actor_id: Optional[str] = Header(default=None, alias="X-Medx-Actor-Id"),
    x_medx_patient_scope: Optional[str] = Header(default=None, alias="X-Medx-Patient-Scope"),
) -> Dict[str, Any]:
    _ensure_api_enabled()
    principal = _principal_from_headers(x_medx_tenant_id, x_medx_actor_id, x_medx_patient_scope)
    service = get_findings_workflow_service()
    try:
        return await asyncio.to_thread(
            service.get_finding_detail,
            principal,
            finding_id=finding_id,
            at_revision_id=at_revision_id,
        )
    except Exception as exc:
        raise _map_repo_error(exc) from exc


@findings_router.post("/findings/{finding_id}/reviews")
async def workflow_submit_review(
    finding_id: str,
    req: FindingReviewRequest,
    x_medx_tenant_id: Optional[str] = Header(default=None, alias="X-Medx-Tenant-Id"),
    x_medx_actor_id: Optional[str] = Header(default=None, alias="X-Medx-Actor-Id"),
    x_medx_patient_scope: Optional[str] = Header(default=None, alias="X-Medx-Patient-Scope"),
) -> Dict[str, Any]:
    _ensure_api_enabled()
    principal = _principal_from_headers(x_medx_tenant_id, x_medx_actor_id, x_medx_patient_scope)
    service = get_findings_workflow_service()
    try:
        return await asyncio.to_thread(
            service.submit_review,
            principal,
            finding_id=finding_id,
            expected_revision_id=req.expected_revision_id,
            decision=req.decision,
            reason=req.reason,
            evidence_viewed=req.evidence_viewed,
        )
    except Exception as exc:
        raise _map_repo_error(exc) from exc