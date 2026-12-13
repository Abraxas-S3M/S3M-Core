"""Authorization helpers for scheduling (synthetic principals)."""

from __future__ import annotations

from fastapi import HTTPException

from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.principal import MedxWorkflowPrincipal


def require_scheduling_reader(principal: MedxWorkflowPrincipal) -> None:
    if not principal.has_capability(MedxCapability.READ):
        raise HTTPException(status_code=403, detail="MEDX scheduling read capability required")


def require_scheduling_admin(principal: MedxWorkflowPrincipal) -> None:
    if principal.has_capability(MedxCapability.SCHEDULING_ADMIN) or principal.has_capability(
        MedxCapability.POLICY_ADMIN
    ):
        return
    raise HTTPException(status_code=403, detail="MEDX scheduling admin capability required")


def require_scheduling_book(principal: MedxWorkflowPrincipal, *, patient_id: str) -> None:
    if principal.has_capability(MedxCapability.PATIENT_CONTRIBUTE):
        if patient_id not in principal.patient_grants and principal.patient_grants:
            raise HTTPException(status_code=403, detail="patient_grant_required")
        return
    if not principal.has_capability(MedxCapability.READ):
        raise HTTPException(status_code=403, detail="MEDX scheduling book capability required")
