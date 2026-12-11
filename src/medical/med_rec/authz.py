"""Authorization for medication reconciliation (synthetic MEDX roles)."""

from __future__ import annotations

from fastapi import HTTPException

from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.principal import MedxWorkflowPrincipal


def require_med_rec_reader(principal: MedxWorkflowPrincipal) -> None:
    if principal.has_capability(MedxCapability.READ):
        return
    if principal.has_capability(MedxCapability.REVIEW):
        return
    raise HTTPException(status_code=403, detail="MEDX med_rec read capability required")


def require_med_rec_clinician(principal: MedxWorkflowPrincipal) -> None:
    if principal.has_capability(MedxCapability.REVIEW):
        return
    raise HTTPException(status_code=403, detail="med_rec_clinician_review_required")
