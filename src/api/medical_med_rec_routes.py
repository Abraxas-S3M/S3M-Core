"""MEDX medication and supplement reconciliation API (MX-14)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from src.medical.flags import medx_api_enabled
from src.medical.med_rec.authz import require_med_rec_clinician, require_med_rec_reader
from src.medical.med_rec.models import (
    IngestSourcesRequest,
    MedRecHealthResponse,
    ReconcileActionRequest,
    ReconciliationView,
)
from src.medical.med_rec.service import get_med_rec_service
from src.medical.workflow.dependencies import get_medx_workflow_fixture_principal
from src.medical.workflow.principal import MedxWorkflowPrincipal

med_rec_router = APIRouter(prefix="/api/medical/med_rec", tags=["MEDX MedRec"])
router = med_rec_router


def _ensure_api_enabled() -> None:
    if not medx_api_enabled():
        raise HTTPException(status_code=503, detail="MEDX API disabled")


@router.get("/health", response_model=MedRecHealthResponse)
async def med_rec_health(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> MedRecHealthResponse:
    _ensure_api_enabled()
    require_med_rec_reader(principal)
    return get_med_rec_service().health(principal=principal, patient_ref="synthetic")


@router.post("/patients/{patient_id}/sources/ingest", response_model=ReconciliationView)
async def ingest_medication_sources(
    patient_id: str,
    body: IngestSourcesRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> ReconciliationView:
    _ensure_api_enabled()
    require_med_rec_reader(principal)
    if body.patient_id != patient_id:
        raise HTTPException(status_code=400, detail="patient_id_mismatch")
    return get_med_rec_service().ingest_sources(principal=principal, patient_id=patient_id, req=body)


@router.get("/patients/{patient_id}/reconciliation", response_model=ReconciliationView)
async def get_reconciliation_view(
    patient_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> ReconciliationView:
    _ensure_api_enabled()
    require_med_rec_reader(principal)
    return get_med_rec_service().build_view(principal=principal, patient_id=patient_id)


@router.post("/patients/{patient_id}/reconcile", response_model=ReconciliationView)
async def clinician_reconcile(
    patient_id: str,
    body: ReconcileActionRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> ReconciliationView:
    _ensure_api_enabled()
    require_med_rec_clinician(principal)
    if body.patient_id != patient_id:
        raise HTTPException(status_code=400, detail="patient_id_mismatch")
    return get_med_rec_service().reconcile(principal=principal, patient_id=patient_id, req=body)
