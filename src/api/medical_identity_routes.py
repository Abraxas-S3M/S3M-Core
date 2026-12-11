"""MEDX patient identity binding review API — synthetic MPI conflict workflow."""

from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from src.medical.pet.errors import MedxPetConflictError, MedxPetForbiddenError, MedxPetStaleWriteError
from src.medical.pet.identity_binding.service import IdentityBindingError, PatientIdentityBindingService, get_patient_identity_binding_service
from src.medical.pet.principal import MedxPrincipal
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.dependencies import get_medx_workflow_principal
from src.medical.workflow.principal import MedxWorkflowPrincipal

identity_router = APIRouter(prefix="/identity", tags=["MEDX Patient Identity"])


class IdentityProposeRequest(BaseModel):
    tenant_id: str = Field(min_length=1, max_length=128)
    identity_key: Dict[str, str]
    internal_patient_id: str = Field(min_length=1, max_length=256)
    evidence: Dict[str, Any] = Field(default_factory=dict)
    authoritative: bool = False


class IdentityDecisionRequest(BaseModel):
    mapping_version_id: str
    expected_version: int = Field(ge=1)
    reviewer_id: str = Field(min_length=1, max_length=128)
    reason_code: str = Field(default="reviewer_action", max_length=128)


class IdentityCorrectRequest(IdentityDecisionRequest):
    correction_internal_patient_id: str = Field(min_length=1, max_length=256)
    evidence: Optional[Dict[str, Any]] = None


def _pet_principal(workflow: MedxWorkflowPrincipal, tenant_id: str, patient_id: str) -> MedxPrincipal:
    if not workflow.allows_patient(patient_id):
        raise HTTPException(status_code=403, detail="patient scope denied")
    return MedxPrincipal(
        tenant_id=tenant_id,
        actor_id=workflow.actor_id,
        allowed_patient_ids=workflow.patient_grants,
        role=workflow.role,
    )


def _handle_pet_errors(exc: BaseException) -> None:
    if isinstance(exc, MedxPetForbiddenError):
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    if isinstance(exc, MedxPetStaleWriteError):
        raise HTTPException(status_code=409, detail="stale_mapping_version") from exc
    if isinstance(exc, MedxPetConflictError):
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if isinstance(exc, IdentityBindingError):
        raise HTTPException(status_code=400, detail=exc.code) from exc
    raise exc


@identity_router.get("/review-queue")
async def identity_review_queue(
    tenant_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    if not principal.has_capability(MedxCapability.REVIEW):
        raise HTTPException(status_code=403, detail="MEDX review capability required")
    svc = get_patient_identity_binding_service()
    pet = MedxPrincipal(
        tenant_id=tenant_id,
        actor_id=principal.actor_id,
        allowed_patient_ids=frozenset({"*"}),
        role=principal.role,
    )
    try:
        return {"items": svc.identity_review_queue(pet)}
    except Exception as exc:
        _handle_pet_errors(exc)
        raise


@identity_router.post("/propose")
async def propose_identity_mapping(
    body: IdentityProposeRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    if not principal.has_capability(MedxCapability.IMPORT):
        raise HTTPException(status_code=403, detail="MEDX import capability required")
    svc = get_patient_identity_binding_service()
    pet = _pet_principal(principal, body.tenant_id, body.internal_patient_id)
    try:
        return svc.propose_mapping(
            pet,
            identity_key=body.identity_key,
            internal_patient_id=body.internal_patient_id,
            evidence=body.evidence,
            authoritative=body.authoritative,
        )
    except Exception as exc:
        _handle_pet_errors(exc)
        raise


@identity_router.post("/confirm")
async def confirm_identity_mapping(
    body: IdentityDecisionRequest,
    tenant_id: str,
    internal_patient_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    if not principal.has_capability(MedxCapability.REVIEW):
        raise HTTPException(status_code=403, detail="MEDX review capability required")
    svc = get_patient_identity_binding_service()
    pet = _pet_principal(principal, tenant_id, internal_patient_id)
    try:
        return svc.confirm_binding(
            pet,
            mapping_version_id=body.mapping_version_id,
            expected_version=body.expected_version,
            reviewer_id=body.reviewer_id,
        )
    except Exception as exc:
        _handle_pet_errors(exc)
        raise


@identity_router.post("/retire")
async def retire_identity_mapping(
    body: IdentityDecisionRequest,
    tenant_id: str,
    internal_patient_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    if not principal.has_capability(MedxCapability.REVIEW):
        raise HTTPException(status_code=403, detail="MEDX review capability required")
    svc = get_patient_identity_binding_service()
    pet = _pet_principal(principal, tenant_id, internal_patient_id)
    try:
        return svc.retire_binding(
            pet,
            mapping_version_id=body.mapping_version_id,
            expected_version=body.expected_version,
            reviewer_id=body.reviewer_id,
            reason_code=body.reason_code,
        )
    except Exception as exc:
        _handle_pet_errors(exc)
        raise


@identity_router.post("/correct")
async def correct_identity_mapping(
    body: IdentityCorrectRequest,
    tenant_id: str,
    internal_patient_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    if not principal.has_capability(MedxCapability.REVIEW):
        raise HTTPException(status_code=403, detail="MEDX review capability required")
    svc = get_patient_identity_binding_service()
    pet = _pet_principal(principal, tenant_id, internal_patient_id)
    try:
        return svc.correct_binding(
            pet,
            mapping_version_id=body.mapping_version_id,
            expected_version=body.expected_version,
            reviewer_id=body.reviewer_id,
            correction_internal_patient_id=body.correction_internal_patient_id,
            reason_code=body.reason_code,
            evidence=body.evidence,
        )
    except Exception as exc:
        _handle_pet_errors(exc)
        raise


@identity_router.get("/reviewer-view")
async def identity_reviewer_view(
    mapping_version_id: str,
    tenant_id: str,
    internal_patient_id: str,
    conflict_id: Optional[int] = None,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    if not principal.has_capability(MedxCapability.REVIEW):
        raise HTTPException(status_code=403, detail="MEDX review capability required")
    svc = get_patient_identity_binding_service()
    pet = _pet_principal(principal, tenant_id, internal_patient_id)
    try:
        return svc.reviewer_view(
            pet, mapping_version_id=mapping_version_id, conflict_id=conflict_id
        )
    except Exception as exc:
        _handle_pet_errors(exc)
        raise


@identity_router.get("/patient-chart")
async def identity_scoped_patient_chart(
    tenant_id: str,
    internal_patient_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_principal),
) -> Dict[str, Any]:
    if not principal.has_capability(MedxCapability.READ):
        raise HTTPException(status_code=403, detail="MEDX read capability required")
    svc = get_patient_identity_binding_service()
    pet = _pet_principal(principal, tenant_id, internal_patient_id)
    try:
        return svc.patient_authorized_chart(pet, internal_patient_id=internal_patient_id)
    except Exception as exc:
        _handle_pet_errors(exc)
        raise
# MX-03 convention export
router = identity_router
