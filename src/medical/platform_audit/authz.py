"""Authorization for platform audit log reads (MX-55)."""

from __future__ import annotations

from fastapi import HTTPException

from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.principal import MedxWorkflowPrincipal


def require_audit_reader(principal: MedxWorkflowPrincipal) -> None:
    if principal.has_capability(MedxCapability.AUDIT_READ) or principal.has_capability(
        MedxCapability.POLICY_ADMIN
    ):
        return
    raise HTTPException(status_code=403, detail="MEDX audit read capability required")
