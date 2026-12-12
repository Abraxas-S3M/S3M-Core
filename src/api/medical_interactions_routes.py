"""MEDX unified interaction screening API (MX-16)."""

from __future__ import annotations

from typing import Dict, List

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from src.medical.flags import medx_api_enabled
from src.medical.precision.interaction_graph import Finding, InteractionReport
from src.medical.precision.interaction_service import get_interaction_screening_service
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.dependencies import get_medx_workflow_fixture_principal
from src.medical.regulatory.basis import CdsBasis, basis_for_interaction_screen
from src.medical.regulatory.boundary import regulatory_function
from src.medical.workflow.principal import MedxWorkflowPrincipal

router = APIRouter(prefix="/api/medical/interactions", tags=["MEDX Interactions"])

_DRAFT_NOTICE = "DRAFT — clinician review required"


def _ensure_api_enabled() -> None:
    if not medx_api_enabled():
        raise HTTPException(status_code=503, detail="MEDX API disabled")


def _require_read(principal: MedxWorkflowPrincipal) -> None:
    if not principal.has_capability(MedxCapability.READ):
        raise HTTPException(status_code=403, detail="read_capability_required")


class InteractionScreenRequest(BaseModel):
    items: List[str] = Field(..., min_length=1, max_length=64)
    phenotypes: Dict[str, str] = Field(default_factory=dict)
    patient_ref: str = Field(default="synthetic", min_length=1, max_length=128)


class FindingResponse(BaseModel):
    severity: str
    mechanism: str
    items: List[str]
    message: str
    source_id: str
    source_version: str
    evidence_pointer: str


class InteractionScreenResponse(BaseModel):
    findings: List[FindingResponse]
    max_severity: str
    draft_notice: str = _DRAFT_NOTICE
    basis: CdsBasis = Field(default_factory=CdsBasis)


def _serialize_finding(f: Finding) -> FindingResponse:
    return FindingResponse(
        severity=f.severity,
        mechanism=f.mechanism,
        items=list(f.items),
        message=f.message,
        source_id=f.source_id,
        source_version=f.source_version,
        evidence_pointer=f.evidence_pointer,
    )


def _serialize_report(rep: InteractionReport) -> InteractionScreenResponse:
    srcs = [f"{f.source_id}:{f.source_version}" for f in rep.findings]
    return InteractionScreenResponse(
        findings=[_serialize_finding(f) for f in rep.findings],
        max_severity=rep.max_severity,
        basis=basis_for_interaction_screen(srcs),
    )


@router.post("/screen", response_model=InteractionScreenResponse)
@regulatory_function(module="interactions", audience="hcp")
async def screen_interactions(
    body: InteractionScreenRequest,
    principal: MedxWorkflowPrincipal = Depends(get_medx_workflow_fixture_principal),
) -> InteractionScreenResponse:
    _ensure_api_enabled()
    _require_read(principal)
    svc = get_interaction_screening_service()
    report = svc.screen(body.items, body.phenotypes, audit_patient_ref=body.patient_ref)
    return _serialize_report(report)
