"""MEDX patient_inputs API — nutrition, supplements, lifestyle, PRO (MX-09)."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from src.medical.flags import medx_api_enabled
from src.medical.patient_inputs.authz import require_clinician_reader, require_patient_self
from src.medical.patient_inputs.models import (
    EntryProvenance,
    LifestyleObservationRequest,
    MealLogRequest,
    ProSubmissionRequest,
    ProvenanceSource,
    SupplementScanRequest,
)
from src.medical.patient_inputs.service import get_patient_inputs_service, reset_patient_inputs_service_cache
from src.medical.platform_hooks import grant_consent
from src.medical.workflow.dependencies import get_medx_workflow_fixture_principal
from src.medical.workflow.principal import MedxWorkflowPrincipal

patient_inputs_router = APIRouter(prefix="/patient-inputs", tags=["MEDX Patient Inputs"])
router = patient_inputs_router

_STATIC = Path(__file__).resolve().parents[1] / "medical" / "workflow" / "static" / "patient"


def _ensure_api() -> None:
    if not medx_api_enabled():
        raise HTTPException(status_code=503, detail="MEDX API disabled")


class DemoResetResponse(BaseModel):
    reset: bool = True


class ProvenanceBody(BaseModel):
    source: ProvenanceSource = ProvenanceSource.PATIENT
    source_detail: Optional[str] = None
    measured_at: datetime
    entered_at: Optional[datetime] = None
    verified: bool = False


def _provenance(body: ProvenanceBody) -> EntryProvenance:
    entered = body.entered_at or datetime.now(tz=body.measured_at.tzinfo)
    return EntryProvenance(
        source=body.source,
        source_detail=body.source_detail,
        measured_at=body.measured_at,
        entered_at=entered,
        verified=body.verified,
    )


@patient_inputs_router.post("/demo/reset")
async def demo_reset(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> DemoResetResponse:
    _ensure_api()
    require_clinician_reader(principal)
    reset_patient_inputs_service_cache()
    return DemoResetResponse()


@patient_inputs_router.get("/cultural-foods")
async def cultural_foods(
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_api()
    require_patient_self(principal, "synthetic-patient")
    return {"foods": get_patient_inputs_service().list_cultural_foods(), "synthetic": True}


@patient_inputs_router.post("/meals")
async def post_meal(
    patient_id: str,
    provenance: ProvenanceBody,
    free_text: Optional[str] = None,
    photo_reference: Optional[str] = None,
    barcode: Optional[str] = None,
    cultural_food_id: Optional[str] = None,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_api()
    require_patient_self(principal, patient_id)
    grant_consent(
        tenant_id=principal.tenant_id or "tenant-alpha-synthetic",
        subject_id=patient_id,
        category="patient_reported_outcome",
        purpose="patient_inputs_capture",
        granted_by=principal.actor_id,
    )
    req = MealLogRequest(
        patient_id=patient_id,
        free_text=free_text,
        photo_reference=photo_reference,
        barcode=barcode,
        cultural_food_id=cultural_food_id,
        provenance=_provenance(provenance),
    )
    return get_patient_inputs_service().log_meal(
        principal=principal, patient_id=patient_id, req=req
    )


class MealJsonRequest(BaseModel):
    patient_id: str
    provenance: ProvenanceBody
    free_text: Optional[str] = None
    photo_reference: Optional[str] = None
    barcode: Optional[str] = None
    cultural_food_id: Optional[str] = None


@patient_inputs_router.post("/meals/json")
async def post_meal_json(
    body: MealJsonRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_api()
    require_patient_self(principal, body.patient_id)
    grant_consent(
        tenant_id=principal.tenant_id or "tenant-alpha-synthetic",
        subject_id=body.patient_id,
        category="patient_reported_outcome",
        purpose="patient_inputs_capture",
        granted_by=principal.actor_id,
    )
    req = MealLogRequest(
        patient_id=body.patient_id,
        free_text=body.free_text,
        photo_reference=body.photo_reference,
        barcode=body.barcode,
        cultural_food_id=body.cultural_food_id,
        provenance=_provenance(body.provenance),
    )
    return get_patient_inputs_service().log_meal(
        principal=principal, patient_id=body.patient_id, req=req
    )


@patient_inputs_router.post("/supplements")
async def post_supplement(
    body: SupplementScanRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_api()
    require_patient_self(principal, body.patient_id)
    grant_consent(
        tenant_id=principal.tenant_id or "tenant-alpha-synthetic",
        subject_id=body.patient_id,
        category="patient_reported_outcome",
        purpose="patient_inputs_capture",
        granted_by=principal.actor_id,
    )
    return get_patient_inputs_service().log_supplement(
        principal=principal, patient_id=body.patient_id, req=body
    )


@patient_inputs_router.post("/lifestyle")
async def post_lifestyle(
    body: LifestyleObservationRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_api()
    require_patient_self(principal, body.patient_id)
    grant_consent(
        tenant_id=principal.tenant_id or "tenant-alpha-synthetic",
        subject_id=body.patient_id,
        category="patient_reported_outcome",
        purpose="patient_inputs_capture",
        granted_by=principal.actor_id,
    )
    return get_patient_inputs_service().log_lifestyle(
        principal=principal, patient_id=body.patient_id, req=body
    )


@patient_inputs_router.post("/pro")
async def post_pro(
    body: ProSubmissionRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_api()
    require_patient_self(principal, body.patient_id)
    grant_consent(
        tenant_id=principal.tenant_id or "tenant-alpha-synthetic",
        subject_id=body.patient_id,
        category="patient_reported_outcome",
        purpose="patient_inputs_capture",
        granted_by=principal.actor_id,
    )
    return get_patient_inputs_service().submit_pro(
        principal=principal, patient_id=body.patient_id, req=body
    )


@patient_inputs_router.get("/clinician/{patient_id}/bundle")
async def clinician_bundle(
    patient_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_api()
    require_clinician_reader(principal)
    bundle = get_patient_inputs_service().clinician_bundle(principal=principal, patient_id=patient_id)
    return bundle.model_dump()


@patient_inputs_router.get("/timeline/{patient_id}")
async def patient_timeline(
    patient_id: str,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _ensure_api()
    require_clinician_reader(principal)
    events = get_patient_inputs_service().timeline_events_only(
        tenant_id=principal.tenant_id or "tenant-alpha-synthetic",
        patient_id=patient_id,
    )
    return {"patient_id": patient_id, "events": events, "synthetic": True}


@patient_inputs_router.get("/ui/{page_name}")
async def patient_inputs_ui(page_name: str) -> FileResponse:
    allowed = {
        "nutrition": "inputs_nutrition.html",
        "supplements": "inputs_supplements.html",
        "lifestyle": "inputs_lifestyle.html",
        "pro": "inputs_pro.html",
    }
    fname = allowed.get(page_name)
    if not fname:
        raise HTTPException(status_code=404, detail="unknown_page")
    path = _STATIC / fname
    if not path.is_file():
        raise HTTPException(status_code=404, detail="page_missing")
    return FileResponse(path)
