"""MEDX pharmacogenomics API (MX-17)."""

from __future__ import annotations

from typing import Any, Dict, List

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from src.medical.flags import medx_api_enabled
from src.medical.pgx.models import (
    PgxHealthResponse,
    PgxLabObservationRequest,
    PgxPatientProfile,
    PgxRecommendation,
    PgxRecommendationRequest,
    PgxReviewTask,
    PgxVcfRunRequest,
)
from src.medical.pgx.service import PgxService, get_pgx_service
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.dependencies import get_medx_workflow_fixture_principal
from src.medical.regulatory.boundary import regulatory_function
from src.medical.workflow.principal import MedxWorkflowPrincipal

pgx_router = APIRouter(prefix="/api/medical/pgx", tags=["MEDX Pgx"])
router = pgx_router

_DRAFT = "DRAFT — clinician review required"


def _ensure_api_enabled() -> None:
    if not medx_api_enabled():
        raise HTTPException(status_code=503, detail="MEDX API disabled")


def _require_read(principal: MedxWorkflowPrincipal) -> None:
    if not principal.has_capability(MedxCapability.READ):
        raise HTTPException(status_code=403, detail="read_capability_required")


class PgxProfileResponse(BaseModel):
    patient_ref: str
    phenotypes: List[Dict[str, Any]]
    review_tasks: List[PgxReviewTask]
    draft_notice: str = _DRAFT


class PgxFhirExportRequest(BaseModel):
    patient_ref: str = Field(default="synthetic-pgx-001", min_length=1, max_length=128)
    drugs: List[str] = Field(default_factory=list, max_length=16)


def _serialize_profile(profile: PgxPatientProfile) -> PgxProfileResponse:
    return PgxProfileResponse(
        patient_ref=profile.patient_ref,
        phenotypes=[p.model_dump() for p in profile.phenotypes],
        review_tasks=profile.review_tasks,
    )


@router.get("/health", response_model=PgxHealthResponse)
async def pgx_health(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
    svc: PgxService = Depends(get_pgx_service),
) -> PgxHealthResponse:
    _ensure_api_enabled()
    _require_read(principal)
    return svc.health(principal=principal, patient_ref="synthetic")


@router.post("/vcf/run", response_model=PgxProfileResponse)
async def pgx_run_vcf(
    body: PgxVcfRunRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
    svc: PgxService = Depends(get_pgx_service),
) -> PgxProfileResponse:
    _ensure_api_enabled()
    _require_read(principal)
    profile = svc.run_from_vcf(
        principal=principal,
        patient_ref=body.patient_ref,
        vcf_path=body.vcf_path,
    )
    return _serialize_profile(profile)


@router.post("/lab/observation", response_model=PgxProfileResponse)
async def pgx_lab_observation(
    body: PgxLabObservationRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
    svc: PgxService = Depends(get_pgx_service),
) -> PgxProfileResponse:
    _ensure_api_enabled()
    _require_read(principal)
    try:
        profile = svc.ingest_lab_observation(
            principal=principal,
            patient_ref=body.patient_ref,
            observation=body.observation,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _serialize_profile(profile)


@router.get("/patients/{patient_ref}/profile", response_model=PgxProfileResponse)
async def pgx_get_profile(
    patient_ref: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
    svc: PgxService = Depends(get_pgx_service),
) -> PgxProfileResponse:
    _ensure_api_enabled()
    _require_read(principal)
    return _serialize_profile(svc.get_profile(patient_ref))


@router.get("/patients/{patient_ref}/interaction-phenotypes")
async def pgx_interaction_phenotypes(
    patient_ref: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
    svc: PgxService = Depends(get_pgx_service),
) -> Dict[str, Any]:
    _ensure_api_enabled()
    _require_read(principal)
    return {
        "patient_ref": patient_ref,
        "phenotypes": svc.interaction_phenotypes(patient_ref),
        "draft_notice": _DRAFT,
    }


@router.post("/recommend", response_model=PgxRecommendation)
@regulatory_function(module="pgx", audience="hcp")
async def pgx_recommend(
    body: PgxRecommendationRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
    svc: PgxService = Depends(get_pgx_service),
) -> PgxRecommendation:
    _ensure_api_enabled()
    _require_read(principal)
    try:
        return svc.recommend(
            principal=principal,
            patient_ref=body.patient_ref,
            gene=body.gene,
            phenotype=body.phenotype,
            drug=body.drug,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/export/fhir")
async def pgx_export_fhir(
    body: PgxFhirExportRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
    svc: PgxService = Depends(get_pgx_service),
) -> Dict[str, Any]:
    _ensure_api_enabled()
    _require_read(principal)
    bundle = svc.export_fhir_bundle(patient_ref=body.patient_ref, drugs=body.drugs)
    bundle["draft_notice"] = _DRAFT
    return bundle
