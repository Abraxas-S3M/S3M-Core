"""MEDX forecast ledger API — synthetic provenance and evaluation only."""

from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from src.medical.flags import medx_api_enabled
from src.medical.forecast.demo_view import render_forecast_demo_page
from src.medical.forecast.fixtures import PATIENT_FORECAST_DEMO, seed_forecast_demo_patient
from src.medical.forecast.models import OutcomeLinkageState
from src.medical.forecast.service import get_medx_forecast_service
from src.medical.pet.errors import MedxPetForbiddenError
from src.medical.pet.principal import MedxPrincipal
from src.medical.pet.service import get_patient_evidence_service

forecast_router = APIRouter(prefix="/forecast", tags=["MEDX Forecast Ledger"])


def _ensure_api_enabled() -> None:
    if not medx_api_enabled():
        raise HTTPException(status_code=503, detail="MEDX API disabled by S3M_MEDX_API_ENABLED")


def _principal_from_headers(
    tenant_id: Optional[str] = None,
    actor_id: Optional[str] = None,
    patient_scope: Optional[str] = None,
) -> MedxPrincipal:
    try:
        return MedxPrincipal.from_headers(
            tenant_id=tenant_id,
            actor_id=actor_id,
            patient_scope=patient_scope,
        )
    except MedxPetForbiddenError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc


class IssueForecastBody(BaseModel):
    patient_id: str
    evidence_checkpoint_commit_seq: int = Field(..., ge=1)
    producer_version: Optional[str] = None
    policy_version: Optional[str] = None
    horizon_days: int = Field(default=90, ge=1, le=365)
    revision_cause: Optional[str] = None
    force_reissue: bool = False


class OutcomeLinkBody(BaseModel):
    forecast_id: str
    linkage_state: str
    source_event_revision_id: Optional[str] = None
    observed_hba1c: Optional[float] = None
    corrects_outcome_record_id: Optional[str] = None


@forecast_router.post("/issue")
async def issue_forecast(
    body: IssueForecastBody,
    tenant_id: Optional[str] = None,
    actor_id: Optional[str] = None,
    patient_scope: Optional[str] = None,
) -> Dict[str, Any]:
    _ensure_api_enabled()
    principal = _principal_from_headers(tenant_id, actor_id, patient_scope)
    svc = get_medx_forecast_service()
    cause = None
    if body.revision_cause:
        from src.medical.forecast.models import ForecastRevisionCause

        cause = ForecastRevisionCause(body.revision_cause)
    try:
        return svc.issue_forecast(
            principal,
            patient_id=body.patient_id,
            evidence_checkpoint_commit_seq=body.evidence_checkpoint_commit_seq,
            producer_version=body.producer_version,
            policy_version=body.policy_version,
            horizon_days=body.horizon_days,
            revision_cause=cause,
            force_reissue=body.force_reissue,
        )
    except MedxPetForbiddenError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@forecast_router.post("/outcome")
async def link_outcome(
    body: OutcomeLinkBody,
    tenant_id: Optional[str] = None,
    actor_id: Optional[str] = None,
    patient_scope: Optional[str] = None,
) -> Dict[str, Any]:
    _ensure_api_enabled()
    principal = _principal_from_headers(tenant_id, actor_id, patient_scope)
    svc = get_medx_forecast_service()
    try:
        return svc.link_outcome(
            principal,
            forecast_id=body.forecast_id,
            linkage_state=OutcomeLinkageState(body.linkage_state),
            source_event_revision_id=body.source_event_revision_id,
            observed_hba1c=body.observed_hba1c,
            corrects_outcome_record_id=body.corrects_outcome_record_id,
        )
    except MedxPetForbiddenError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="forecast not found") from exc


@forecast_router.get("/patients/{patient_id}/history")
async def forecast_history(
    patient_id: str,
    tenant_id: Optional[str] = None,
    actor_id: Optional[str] = None,
    patient_scope: Optional[str] = None,
    binding_grants: Optional[str] = Query(default=None, description="comma-separated binding ids"),
) -> Dict[str, Any]:
    _ensure_api_enabled()
    principal = _principal_from_headers(tenant_id, actor_id, patient_scope)
    grants = None
    if binding_grants is not None:
        grants = {int(x.strip()) for x in binding_grants.split(",") if x.strip().isdigit()}
    svc = get_medx_forecast_service()
    try:
        return svc.list_forecast_history(principal, patient_id=patient_id, granted_binding_ids=grants)
    except MedxPetForbiddenError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@forecast_router.get("/cohort/evaluation")
async def cohort_evaluation(
    tenant_id: Optional[str] = None,
    actor_id: Optional[str] = None,
    patient_scope: Optional[str] = None,
) -> Dict[str, Any]:
    _ensure_api_enabled()
    principal = _principal_from_headers(tenant_id, actor_id, patient_scope)
    return get_medx_forecast_service().cohort_evaluation(principal)


@forecast_router.get("/demo/comparison")
async def demo_comparison(
    forecast_a: str,
    forecast_b: str,
    patient_id: str = PATIENT_FORECAST_DEMO,
    tenant_id: Optional[str] = None,
    actor_id: Optional[str] = None,
    patient_scope: Optional[str] = None,
    binding_grants: Optional[str] = None,
) -> Dict[str, Any]:
    _ensure_api_enabled()
    principal = _principal_from_headers(tenant_id, actor_id, patient_scope)
    grants = None
    if binding_grants is not None:
        grants = {int(x.strip()) for x in binding_grants.split(",") if x.strip().isdigit()}
    svc = get_medx_forecast_service()
    try:
        return svc.clinician_demo_comparison(
            principal,
            patient_id=patient_id,
            forecast_ids=[forecast_a, forecast_b],
            granted_binding_ids=grants,
        )
    except (MedxPetForbiddenError, ValueError) as exc:
        status = 403 if isinstance(exc, MedxPetForbiddenError) else 400
        raise HTTPException(status_code=status, detail=str(exc)) from exc


@forecast_router.get("/demo/view", response_class=HTMLResponse)
async def demo_view_html(
    forecast_a: str,
    forecast_b: str,
    patient_id: str = PATIENT_FORECAST_DEMO,
    tenant_id: Optional[str] = None,
    actor_id: Optional[str] = None,
    patient_scope: Optional[str] = None,
) -> HTMLResponse:
    payload = await demo_comparison(
        forecast_a=forecast_a,
        forecast_b=forecast_b,
        patient_id=patient_id,
        tenant_id=tenant_id,
        actor_id=actor_id,
        patient_scope=patient_scope,
    )
    return HTMLResponse(render_forecast_demo_page(payload))


@forecast_router.post("/demo/seed")
async def seed_demo(
    tenant_id: Optional[str] = None,
    actor_id: Optional[str] = None,
    patient_scope: Optional[str] = None,
) -> Dict[str, Any]:
    _ensure_api_enabled()
    principal = _principal_from_headers(tenant_id, actor_id, patient_scope)
    evidence = get_patient_evidence_service()
    return seed_forecast_demo_patient(evidence, principal)
# MX-03 convention export
router = forecast_router
