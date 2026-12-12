"""Authorization for clinician grounding endpoints."""

from __future__ import annotations

from fastapi import HTTPException

from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.principal import MedxWorkflowPrincipal


def require_grounding_clinician(principal: MedxWorkflowPrincipal) -> None:
    if not principal.has_capability(MedxCapability.REVIEW):
        raise HTTPException(status_code=403, detail="MEDX grounding requires clinician review capability")
