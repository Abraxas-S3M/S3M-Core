"""Terminology API — clinician and operator principals only (not patients)."""

from __future__ import annotations

from fastapi import HTTPException

from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.principal import MedxWorkflowPrincipal


def require_terminology_principal(principal: MedxWorkflowPrincipal) -> None:
    """Clinician workflows (review) or platform operators (policy admin)."""
    if principal.has_capability(MedxCapability.POLICY_ADMIN):
        return
    if principal.has_capability(MedxCapability.REVIEW) and principal.has_capability(MedxCapability.READ):
        return
    raise HTTPException(status_code=403, detail="MEDX terminology requires clinician or operator capability")
