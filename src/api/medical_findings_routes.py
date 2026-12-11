"""MEDX durable findings routes — MedxWorkflowPrincipal on the shared workflow server."""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from src.api.medx_workflow_models import FindingReviewRequest
from src.medical.pet.errors import (
    MedxPetConflictError,
    MedxPetForbiddenError,
    MedxPetNotFoundError,
    MedxPetStaleWriteError,
)
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.dependencies import get_medx_workflow_principal
from src.medical.workflow.findings_service import get_findings_workflow_service
from src.medical.workflow.principal import MedxWorkflowPrincipal
from src.medical.workflow.principal_adapter import to_pet_principal

LOGGER = logging.getLogger(__name__)

findings_router = APIRouter(tags=["MEDX Findings"])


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


@findings_router.get("/findings")
async def workflow_list_findings(
    patient_id: str = Query(..., min_length=1),
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> List[Dict[str, Any]]:
    if not principal.has_capability(MedxCapability.READ):
        raise HTTPException(status_code=403, detail="MEDX read capability required")
    pet = to_pet_principal(principal)
    service = get_findings_workflow_service()
    try:
        return await asyncio.to_thread(service.list_findings, pet, patient_id=patient_id)
    except Exception as exc:
        raise _map_repo_error(exc) from exc


@findings_router.get("/findings/{finding_id}")
async def workflow_finding_detail(
    finding_id: str,
    at_revision_id: Optional[str] = Query(default=None),
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    if not principal.has_capability(MedxCapability.READ):
        raise HTTPException(status_code=403, detail="MEDX read capability required")
    pet = to_pet_principal(principal)
    service = get_findings_workflow_service()
    try:
        return await asyncio.to_thread(
            service.get_finding_detail,
            pet,
            finding_id=finding_id,
            at_revision_id=at_revision_id,
        )
    except Exception as exc:
        raise _map_repo_error(exc) from exc


@findings_router.post("/findings/{finding_id}/reviews")
async def workflow_submit_review(
    finding_id: str,
    req: FindingReviewRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    if not principal.has_capability(MedxCapability.REVIEW):
        raise HTTPException(status_code=403, detail="MEDX review capability required")
    pet = to_pet_principal(principal)
    service = get_findings_workflow_service()
    try:
        return await asyncio.to_thread(
            service.submit_review,
            pet,
            finding_id=finding_id,
            expected_revision_id=req.expected_revision_id,
            decision=req.decision,
            reason=req.reason,
            evidence_viewed=req.evidence_viewed,
        )
    except Exception as exc:
        LOGGER.debug("finding review failed", exc_info=True)
        raise _map_repo_error(exc) from exc
# MX-03 convention export
router = findings_router
