"""Authorization for care plan administration (synthetic MEDX roles)."""

from __future__ import annotations

from fastapi import HTTPException

from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.principal import MedxWorkflowPrincipal


def require_care_plan_clinician(principal: MedxWorkflowPrincipal) -> None:
    if principal.has_capability(MedxCapability.REVIEW) or principal.has_capability(MedxCapability.READ):
        return
    raise HTTPException(status_code=403, detail="care_plan_admin_forbidden")


def require_care_plan_patient_scope(principal: MedxWorkflowPrincipal, patient_id: str) -> None:
    if principal.has_capability(MedxCapability.REVIEW) or principal.has_capability(MedxCapability.READ):
        return
    if principal.has_capability(MedxCapability.PATIENT_RESPOND) and principal.allows_patient(patient_id):
        return
    raise HTTPException(status_code=403, detail="care_plan_patient_scope_denied")
