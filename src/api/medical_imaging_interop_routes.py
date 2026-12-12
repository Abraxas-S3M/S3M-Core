"""MEDX imaging interoperability — DICOMweb search, OHIF hand-off, MONAI sandbox (MX-25)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from src.medical.imaging.constants import DEMO_IMAGING_SOURCE
from src.medical.imaging.interop_service import ImagingInteropService
from src.medical.imaging.monai_sandbox import MonaiSandboxAdmissionError, MonaiSandboxJobRequest
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.dependencies import get_medx_workflow_fixture_principal
from src.medical.regulatory.boundary import RegulatoryBoundaryError, require_device_candidate_allowed
from src.medical.workflow.principal import MedxWorkflowPrincipal

imaging_interop_router = APIRouter(prefix="/imaging/interop", tags=["MEDX Imaging Interop"])
router = imaging_interop_router

_SERVICE = ImagingInteropService()


def _require_imaging_reader(principal: MedxWorkflowPrincipal) -> None:
    if not (
        principal.has_capability(MedxCapability.READ)
        or principal.has_capability(MedxCapability.REVIEW)
    ):
        raise HTTPException(status_code=403, detail="MEDX imaging read capability required")


class DicomWebSearchRequest(BaseModel):
    patient_id: str = Field(..., min_length=1)
    source_system: str = Field(default=DEMO_IMAGING_SOURCE)
    study_instance_uid: Optional[str] = None
    use_recorded_fixture: bool = True


class OhifHandoffRequest(BaseModel):
    patient_id: str = Field(..., min_length=1)
    source_system: str = Field(default=DEMO_IMAGING_SOURCE)
    study_instance_uid: str = Field(..., min_length=1)


class MonaiSandboxSubmitRequest(BaseModel):
    bundle_model_id: str = Field(..., min_length=1)
    study_instance_uids: List[str] = Field(..., min_length=1)
    validation_mode: bool = False


@router.post("/dicomweb/studies/search")
async def dicomweb_search_studies(
    body: DicomWebSearchRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _require_imaging_reader(principal)
    return _SERVICE.search_studies(
        principal=principal,
        patient_id=body.patient_id,
        source_system=body.source_system,
        study_instance_uid=body.study_instance_uid,
        use_recorded_fixture=body.use_recorded_fixture,
    )


@router.post("/ohif/handoff")
async def ohif_viewer_handoff(
    body: OhifHandoffRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _require_imaging_reader(principal)
    result = _SERVICE.ohif_handoff(
        principal=principal,
        patient_id=body.patient_id,
        source_system=body.source_system,
        study_instance_uid=body.study_instance_uid,
    )
    if not result.get("allowed"):
        raise HTTPException(status_code=403, detail=result.get("access"))
    return result


@router.post("/monai/sandbox/jobs")
async def monai_sandbox_enqueue(
    body: MonaiSandboxSubmitRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> Dict[str, Any]:
    _require_imaging_reader(principal)
    try:
        require_device_candidate_allowed("imaging_interop")
    except RegulatoryBoundaryError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    try:
        job = _SERVICE.enqueue_monai_job(
            principal=principal,
            request=MonaiSandboxJobRequest(
                bundle_model_id=body.bundle_model_id,
                study_instance_uids=body.study_instance_uids,
                validation_mode=body.validation_mode,
            ),
        )
    except MonaiSandboxAdmissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return job.to_dict()
