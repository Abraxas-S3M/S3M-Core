"""Authorization for security telemetry operators (synthetic MEDX)."""

from __future__ import annotations

from fastapi import HTTPException

from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.principal import MedxWorkflowPrincipal


def require_security_operator(principal: MedxWorkflowPrincipal) -> None:
    if not principal.has_capability(MedxCapability.POLICY_ADMIN):
        raise HTTPException(status_code=403, detail="MEDX security operator capability required")
