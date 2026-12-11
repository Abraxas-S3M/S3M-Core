"""Authorization helpers for precision diagnostics and treatment scoring."""

from __future__ import annotations

from fastapi import HTTPException

from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.principal import MedxWorkflowPrincipal


def require_precision_reader(principal: MedxWorkflowPrincipal) -> None:
    if not principal.has_capability(MedxCapability.READ):
        raise HTTPException(status_code=403, detail="precision_read_capability_required")


def require_patient_grant(principal: MedxWorkflowPrincipal, patient_id: str) -> None:
    if principal.patient_grants and not principal.allows_patient(patient_id):
        raise HTTPException(status_code=403, detail="patient_grant_required")
