"""MEDX de-identification API — synthetic notes and FHIR bundles only."""

from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from src.medical.deid.models import DeidMethod
from src.medical.deid.service import DeidentificationService
from src.medical.flags import medx_api_enabled
from src.medical.platform_hooks import t
from src.medical.workflow.dependencies import get_medx_workflow_fixture_principal
from src.medical.workflow.principal import MedxWorkflowPrincipal

router = APIRouter(prefix="/deid", tags=["MEDX De-identification"])


def _service() -> DeidentificationService:
    return DeidentificationService()


def _ensure_api_enabled() -> None:
    if not medx_api_enabled():
        raise HTTPException(status_code=503, detail="MEDX API disabled")


class TextDeidRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=512_000)
    patient_key: str = Field(..., min_length=1, max_length=128)
    language: str = Field(default="en", pattern="^(en|ar)$")
    method: DeidMethod = DeidMethod.SAFE_HARBOR


class TextDeidResponse(BaseModel):
    deidentified_text: str
    attestation_id: str
    output_sha256: str
    draft_notice: str


class FhirDeidRequest(BaseModel):
    bundle: Dict[str, Any]
    method: DeidMethod = DeidMethod.SAFE_HARBOR


class FhirDeidResponse(BaseModel):
    bundle: Dict[str, Any]
    attestation_id: str
    output_sha256: str
    draft_notice: str


@router.post("/text", response_model=TextDeidResponse)
async def deidentify_text(
    body: TextDeidRequest,
    _: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> TextDeidResponse:
    _ensure_api_enabled()
    svc = _service()
    try:
        deid_text, att = svc.deidentify_text(
            text=body.text,
            patient_key=body.patient_key,
            language=body.language,
            method=body.method,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    notice = t("deid.draft_notice", locale=body.language)
    return TextDeidResponse(
        deidentified_text=deid_text,
        attestation_id=att.attestation_id,
        output_sha256=att.output_sha256,
        draft_notice=notice,
    )


@router.post("/fhir", response_model=FhirDeidResponse)
async def deidentify_fhir(
    body: FhirDeidRequest,
    _: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> FhirDeidResponse:
    _ensure_api_enabled()
    if body.bundle.get("resourceType") != "Bundle":
        raise HTTPException(status_code=400, detail="bundle.resourceType must be Bundle")
    svc = _service()
    try:
        out_bundle, att = svc.deidentify_fhir_bundle(body.bundle, method=body.method)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    notice = t("deid.draft_notice", locale="en")
    return FhirDeidResponse(
        bundle=out_bundle,
        attestation_id=att.attestation_id,
        output_sha256=att.output_sha256,
        draft_notice=notice,
    )
