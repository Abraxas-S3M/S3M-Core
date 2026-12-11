"""MEDX molecular hypothesis lab API — researcher-only, synthetic experiments."""

from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from src.medical.flags import medx_api_enabled
from src.medical.pet.errors import MedxPetForbiddenError
from src.medical.pet.principal import MedxPrincipal
from src.medical.research_lab.authz import ResearchLabAuthorizationError
from src.medical.research_lab.models import ExperimentSpec, MolecularModelKind
from src.medical.research_lab.service import get_research_lab_service

research_lab_router = APIRouter(prefix="/api/medical/research_lab", tags=["MEDX Research Lab"])
router = research_lab_router


def _ensure_api_enabled() -> None:
    if not medx_api_enabled():
        raise HTTPException(status_code=503, detail="MEDX API disabled by S3M_MEDX_API_ENABLED")


def _principal(
    tenant_id: Optional[str] = None,
    actor_id: Optional[str] = None,
    role: Optional[str] = None,
) -> MedxPrincipal:
    try:
        return MedxPrincipal.from_headers(
            tenant_id=tenant_id or "tenant-medx-research-demo",
            actor_id=actor_id or "researcher-demo",
            patient_scope=None,
            role=role or "researcher",
        )
    except MedxPetForbiddenError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc


class ExperimentCreateBody(BaseModel):
    model_kind: MolecularModelKind
    dataset_version: str = Field(..., min_length=1, max_length=128)
    parameters: Dict[str, Any] = Field(default_factory=dict)
    synthetic_cohort_ref: str = Field(default="synthetic-scrna-cohort-v1", max_length=128)


class PromoteBody(BaseModel):
    output_id: str
    summary: str = Field(..., min_length=1, max_length=4096)


@router.get("/health")
async def research_lab_health(
    tenant_id: Optional[str] = None,
    actor_id: Optional[str] = None,
    role: Optional[str] = None,
) -> Dict[str, Any]:
    _ensure_api_enabled()
    principal = _principal(tenant_id=tenant_id, actor_id=actor_id, role=role)
    try:
        return get_research_lab_service().health(principal=principal).model_dump()
    except ResearchLabAuthorizationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.get("/status")
async def research_lab_status() -> Dict[str, Any]:
    _ensure_api_enabled()
    return get_research_lab_service().status()


@router.post("/experiments")
async def create_experiment(
    body: ExperimentCreateBody,
    tenant_id: Optional[str] = None,
    actor_id: Optional[str] = None,
    role: Optional[str] = None,
) -> Dict[str, Any]:
    _ensure_api_enabled()
    principal = _principal(tenant_id=tenant_id, actor_id=actor_id, role=role)
    spec = ExperimentSpec(
        model_kind=body.model_kind,
        dataset_version=body.dataset_version,
        parameters=body.parameters,
        synthetic_cohort_ref=body.synthetic_cohort_ref,
    )
    try:
        return get_research_lab_service().create_experiment(principal, spec)
    except ResearchLabAuthorizationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.post("/experiments/{experiment_id}/run")
async def run_experiment(
    experiment_id: str,
    tenant_id: Optional[str] = None,
    actor_id: Optional[str] = None,
    role: Optional[str] = None,
) -> Dict[str, Any]:
    _ensure_api_enabled()
    principal = _principal(tenant_id=tenant_id, actor_id=actor_id, role=role)
    try:
        return get_research_lab_service().run_experiment(principal, experiment_id=experiment_id)
    except ResearchLabAuthorizationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/promote")
async def promote_validated_study(
    body: PromoteBody,
    tenant_id: Optional[str] = None,
    actor_id: Optional[str] = None,
    role: Optional[str] = None,
) -> Dict[str, Any]:
    _ensure_api_enabled()
    principal = _principal(tenant_id=tenant_id, actor_id=actor_id, role=role)
    try:
        return get_research_lab_service().promote_output(
            principal, output_id=body.output_id, summary=body.summary
        )
    except (ResearchLabAuthorizationError, PermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
