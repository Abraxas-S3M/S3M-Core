"""MEDX precision API — signature/differential (MX-20), scoring (MX-21), UI (MX-22)."""

from __future__ import annotations

from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from src.medical.flags import medx_api_enabled
from src.medical.precision import engine_port
from src.medical.precision.authz import require_patient_grant, require_precision_reader
from src.medical.precision.diagnostic_service import get_personalized_diagnostic_service
from src.medical.precision.models import (
    OutcomeUpdateRequest,
    OutcomeUpdateResponse,
    PersonalHealthSignature,
    PersonalizedDiagnosticProfile,
    RouteExplanationResponse,
    ScoreRoutesRequest,
    ScoreRoutesResponse,
    SourceFactRef,
)
from src.medical.precision.signature import get_personal_health_signature_service
from src.medical.precision.treatment_route_service import get_treatment_route_score_service
from src.medical.precision.ui_models import (
    ClinicianPrecisionView,
    PatientPrecisionView,
    PatientReleaseRecord,
    TreatmentRouteRow,
)
from src.medical.precision.ui_service import get_precision_ui_service
from src.medical.precision.ui_store import get_precision_ui_store
from src.medical.regulatory.boundary import (
    RegulatoryBoundaryError,
    assert_release_allowed,
    regulatory_function,
)
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.dependencies import get_medx_workflow_fixture_principal
from src.medical.workflow.principal import MedxWorkflowPrincipal

router = APIRouter(prefix="/api/medical/precision", tags=["MEDX Precision"])


def _ensure_api_enabled() -> None:
    if not medx_api_enabled():
        raise HTTPException(status_code=503, detail="MEDX API disabled")


def _require_read(principal: MedxWorkflowPrincipal) -> None:
    if not principal.has_capability(MedxCapability.READ):
        raise HTTPException(status_code=403, detail="read_capability_required")


def _require_review(principal: MedxWorkflowPrincipal) -> None:
    if not principal.has_capability(MedxCapability.REVIEW):
        raise HTTPException(status_code=403, detail="review_capability_required")


class DifferentialBody(BaseModel):
    table_id: str = Field(default="synthetic_respiratory_v1", min_length=1, max_length=128)
    findings: Dict[str, Optional[bool]] = Field(default_factory=dict)
    finding_provenance: Dict[str, List[SourceFactRef]] = Field(default_factory=dict)
    request_narrative: bool = False
    patient_hpo_ids: List[str] = Field(default_factory=list)
    symptom_texts: List[str] = Field(default_factory=list)
    include_rare_disease_candidates: bool = False


# --- MX-20 signature and differential ---


@router.get("/{patient_id}/signature", response_model=PersonalHealthSignature)
async def get_personal_health_signature(
    patient_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> PersonalHealthSignature:
    _ensure_api_enabled()
    require_precision_reader(principal)
    require_patient_grant(principal, patient_id)
    try:
        return get_personal_health_signature_service().build(principal=principal, patient_id=patient_id)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.post("/{patient_id}/differential", response_model=PersonalizedDiagnosticProfile)
@regulatory_function(module="precision_diagnostics", audience="hcp")
async def post_personalized_differential(
    patient_id: str,
    body: DifferentialBody,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> PersonalizedDiagnosticProfile:
    _ensure_api_enabled()
    require_precision_reader(principal)
    require_patient_grant(principal, patient_id)
    try:
        return get_personalized_diagnostic_service().build_profile(
            principal=principal,
            patient_id=patient_id,
            table_id=body.table_id,
            findings=body.findings,
            finding_provenance=body.finding_provenance,
            request_narrative=body.request_narrative,
            patient_hpo_ids=body.patient_hpo_ids,
            symptom_texts=body.symptom_texts,
            include_rare_disease_candidates=body.include_rare_disease_candidates,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


# --- MX-21 treatment route scoring ---


@router.post("/{patient_id}/routes/score", response_model=ScoreRoutesResponse)
@regulatory_function(module="precision", audience="hcp")
async def score_treatment_routes(
    patient_id: str,
    body: ScoreRoutesRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> ScoreRoutesResponse:
    _ensure_api_enabled()
    require_precision_reader(principal)
    svc = get_treatment_route_score_service()
    return svc.score_routes(
        patient_id=patient_id,
        req=body,
        principal=principal,
        consent_tenant_id="synthetic-tenant-a",
    )


@router.get("/{patient_id}/routes/{score_id}/explanation", response_model=RouteExplanationResponse)
async def explain_treatment_route_score(
    patient_id: str,
    score_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> RouteExplanationResponse:
    _ensure_api_enabled()
    require_precision_reader(principal)
    svc = get_treatment_route_score_service()
    try:
        return svc.get_explanation(patient_id, score_id)
    except KeyError:
        raise HTTPException(status_code=404, detail="score_not_found") from None


@router.post("/{patient_id}/routes/outcome", response_model=OutcomeUpdateResponse)
async def update_route_outcome(
    patient_id: str,
    body: OutcomeUpdateRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> OutcomeUpdateResponse:
    _ensure_api_enabled()
    require_precision_reader(principal)
    svc = get_treatment_route_score_service()
    return svc.update_outcome(
        patient_id=patient_id,
        req=body,
        principal=principal,
        consent_tenant_id="synthetic-tenant-a",
    )


# --- MX-22 precision engine UI ---


@router.get("/cases/default")
async def default_case() -> dict:
    _ensure_api_enabled()
    return {"case_id": engine_port.default_case_id()}


@router.get("/cases/{case_id}/clinician", response_model=ClinicianPrecisionView)
async def clinician_precision_view(
    case_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> ClinicianPrecisionView:
    _ensure_api_enabled()
    _require_read(principal)
    try:
        return get_precision_ui_service().clinician_view(case_id)
    except (KeyError, FileNotFoundError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/cases/{case_id}/routes/{route_id}/dimensions", response_model=TreatmentRouteRow)
async def route_dimension_breakdown(
    case_id: str,
    route_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> TreatmentRouteRow:
    _ensure_api_enabled()
    _require_read(principal)
    try:
        return get_precision_ui_service().route_dimensions(case_id, route_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="route_not_found") from exc


@router.get("/cases/{case_id}/patient", response_model=PatientPrecisionView)
async def patient_precision_view(
    case_id: str,
    locale: str = Query(default="en", min_length=2, max_length=8),
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> PatientPrecisionView:
    _ensure_api_enabled()
    _require_read(principal)
    store = get_precision_ui_store()
    released = store.is_patient_released(case_id)
    try:
        assert_release_allowed(
            "precision_ui",
            "patient",
            f"release:{case_id}" if released else None,
        )
    except RegulatoryBoundaryError:
        raise HTTPException(status_code=403, detail="clinician_approval_required") from None
    try:
        return engine_port.patient_view(case_id, locale, released=True)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/cases/{case_id}/patient-release", response_model=PatientReleaseRecord)
async def approve_patient_precision_summary(
    case_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> PatientReleaseRecord:
    _ensure_api_enabled()
    _require_review(principal)
    get_precision_ui_service().approve_patient_release(case_id=case_id, principal=principal)
    row = get_precision_ui_store()
    return PatientReleaseRecord(
        case_id=case_id,
        approved=row.is_patient_released(case_id),
        approved_by=principal.actor_id,
    )
