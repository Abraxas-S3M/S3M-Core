"""Genomic review purpose and source grants — enforced on read paths, fail closed."""

from __future__ import annotations

from typing import Iterable, Optional

from fastapi import HTTPException

from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.principal import MedxWorkflowPrincipal

# Declared purpose for specialist routing and genomic evidence APIs (not from request bodies alone).
GENOMIC_REVIEW_PURPOSE = "review_germline_laboratory_evidence"

ALLOWED_GENOMIC_PURPOSES = frozenset({GENOMIC_REVIEW_PURPOSE, "audit_trail"})


def assert_genomic_review_access(
    principal: MedxWorkflowPrincipal,
    *,
    patient_id: str,
    source_id: str,
    purpose: Optional[str] = None,
) -> None:
    """Server-derived principal must carry read + genomic review and source grant."""
    if not principal.has_capability(MedxCapability.READ):
        raise HTTPException(status_code=403, detail="medx:read required")
    if not principal.has_capability(MedxCapability.GENOMIC_REVIEW):
        raise HTTPException(status_code=403, detail="medx:genomic_review required")
    if not principal.allows_patient(patient_id):
        raise HTTPException(status_code=403, detail="patient_grant_denied")
    if not principal.allows_source(source_id):
        raise HTTPException(status_code=403, detail="source_grant_denied")
    if purpose is not None:
        token = (purpose or "").strip()
        if token not in ALLOWED_GENOMIC_PURPOSES:
            raise HTTPException(status_code=403, detail="genomic_purpose_denied")

    from src.medical.access_lifecycle.models import AccessCheckContext, CheckSurface
    from src.medical.access_lifecycle.service import get_medx_access_lifecycle_service

    lifecycle = get_medx_access_lifecycle_service()
    if lifecycle.lifecycle_enabled_for(principal):
        decision = lifecycle.evaluate(
            principal,
            AccessCheckContext(
                surface=CheckSurface.AGGREGATE_VIEW,
                patient_id=patient_id,
                source_id=source_id,
                source_category="genomics",
                purpose=GENOMIC_REVIEW_PURPOSE,
                action="genomic_review",
            ),
        )
        if not decision.allowed:
            raise HTTPException(status_code=403, detail="genomic_lifecycle_denied")


def filter_source_ids(ids: Iterable[str], principal: MedxWorkflowPrincipal) -> list[str]:
    return [sid for sid in ids if principal.allows_source(sid)]