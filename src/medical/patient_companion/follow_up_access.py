"""Authorization helpers for patient companion routes."""

from __future__ import annotations

from typing import Any, Dict

from fastapi import HTTPException

from src.medical.workflow.access import reject_impersonation, require_patient
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.principal import MedxWorkflowPrincipal


def require_patient_respond(principal: MedxWorkflowPrincipal) -> None:
    if not principal.has_capability(MedxCapability.PATIENT_RESPOND):
        raise HTTPException(status_code=403, detail="MEDX patient respond capability required")


def require_clinician_review(principal: MedxWorkflowPrincipal) -> None:
    if not principal.has_capability(MedxCapability.REVIEW):
        raise HTTPException(status_code=403, detail="MEDX review capability required")


def patient_scope_from_principal(principal: MedxWorkflowPrincipal) -> str:
    """Synthetic demo patients carry a single explicit patient grant."""
    if principal.allows_patient("*"):
        raise HTTPException(status_code=403, detail="Patient principal must be scoped to one patient")
    for grant in principal.patient_grants:
        if grant.endswith("*"):
            continue
        return grant
    raise HTTPException(status_code=403, detail="No patient grant on principal")


def assert_patient_actor(principal: MedxWorkflowPrincipal, patient_id: str) -> None:
    reject_impersonation(principal, None)
    require_patient_respond(principal)
    if principal.has_capability(MedxCapability.PATIENT_CONTRIBUTE):
        from src.medical.patient_companion.binding import resolve_verified_binding

        binding = resolve_verified_binding(principal)
        if binding.patient_id != (patient_id or "").strip():
            raise HTTPException(status_code=403, detail="Patient actor may only act as verified binding")
        return
    require_patient(principal, patient_id)
    scoped = patient_scope_from_principal(principal)
    if scoped != patient_id:
        raise HTTPException(status_code=403, detail="Patient actor may only act as granted patient identity")