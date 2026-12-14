"""Authorization for clinician console APIs (MX-55)."""

from __future__ import annotations

from fastapi import HTTPException

from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.principal import MedxWorkflowPrincipal


def require_patient_read(principal: MedxWorkflowPrincipal) -> None:
    if principal.has_capability(MedxCapability.PATIENT_READ) or principal.has_capability(
        MedxCapability.READ
    ):
        return
    raise HTTPException(status_code=403, detail="MEDX patient read capability required")
