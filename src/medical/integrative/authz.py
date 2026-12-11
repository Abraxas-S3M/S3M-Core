"""Authorization helpers for `integrative` (synthetic principals only)."""

from __future__ import annotations

from fastapi import HTTPException

from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.principal import MedxWorkflowPrincipal


def require_integrative_reader(principal: MedxWorkflowPrincipal) -> None:
    if not principal.has_capability(MedxCapability.READ):
        raise HTTPException(status_code=403, detail="MEDX integrative read capability required")
