"""MEDX precision — personal health signature and personalized diagnostic profile (MX-20)."""

from __future__ import annotations

from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from src.medical.flags import medx_api_enabled
from src.medical.precision.authz import require_patient_grant, require_precision_reader
from src.medical.precision.diagnostic_service import get_personalized_diagnostic_service
from src.medical.precision.models import (
    PersonalHealthSignature,
    PersonalizedDiagnosticProfile,
    SourceFactRef,
)
from src.medical.precision.signature import get_personal_health_signature_service
from src.medical.workflow.dependencies import get_medx_workflow_fixture_principal
from src.medical.workflow.principal import MedxWorkflowPrincipal

router = APIRouter(prefix="/api/medical/precision", tags=["MEDX Precision"])


def _ensure_api_enabled() -> None:
    if not medx_api_enabled():
        raise HTTPException(status_code=503, detail="MEDX API disabled by S3M_MEDX_API_ENABLED")


class DifferentialBody(BaseModel):
    table_id: str = Field(default="synthetic_respiratory_v1", min_length=1, max_length=128)
    findings: Dict[str, Optional[bool]] = Field(default_factory=dict)
    finding_provenance: Dict[str, List[SourceFactRef]] = Field(default_factory=dict)
    request_narrative: bool = False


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
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
