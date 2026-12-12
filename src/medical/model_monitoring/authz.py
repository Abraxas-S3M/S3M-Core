"""Authorization for model monitoring admin endpoints."""

from __future__ import annotations

from fastapi import HTTPException

from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.principal import MedxWorkflowPrincipal


def require_model_monitoring_admin(principal: MedxWorkflowPrincipal) -> None:
    if not principal.has_capability(MedxCapability.POLICY_ADMIN):
        raise HTTPException(status_code=403, detail="MEDX model_monitoring admin capability required")


def require_model_monitoring_reader(principal: MedxWorkflowPrincipal) -> None:
    if not (
        principal.has_capability(MedxCapability.READ)
        or principal.has_capability(MedxCapability.POLICY_ADMIN)
    ):
        raise HTTPException(status_code=403, detail="MEDX model_monitoring read capability required")
