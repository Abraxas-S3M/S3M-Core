"""Authorization for patient_inputs routes (synthetic principals)."""

from __future__ import annotations

from fastapi import HTTPException

from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.principal import MedxWorkflowPrincipal


def require_clinician_reader(principal: MedxWorkflowPrincipal) -> None:
    if principal.has_capability(MedxCapability.REVIEW) or principal.has_capability(MedxCapability.READ):
        return
    raise HTTPException(status_code=403, detail="patient_inputs_clinician_forbidden")


def require_patient_self(principal: MedxWorkflowPrincipal, patient_id: str) -> None:
    if principal.has_capability(MedxCapability.REVIEW) or principal.has_capability(MedxCapability.READ):
        return
    if principal.has_capability(MedxCapability.PATIENT_RESPOND) and principal.allows_patient(patient_id):
        return
    raise HTTPException(status_code=403, detail="patient_inputs_patient_scope_denied")
