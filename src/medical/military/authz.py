"""Authorization helpers for military health — commander aggregates vs clinician packets."""

from __future__ import annotations

from fastapi import HTTPException

from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.principal import MedxWorkflowPrincipal


def is_commander_aggregate_role(principal: MedxWorkflowPrincipal) -> bool:
    """Commanders carry operational metrics without clinical board completion authority."""
    return principal.has_capability(MedxCapability.OPERATIONAL_METRICS) and not principal.has_capability(
        MedxCapability.REVIEW
    )


def require_military_reader(principal: MedxWorkflowPrincipal) -> None:
    if principal.has_capability(MedxCapability.READ) or principal.has_capability(
        MedxCapability.OPERATIONAL_METRICS
    ):
        return
    raise HTTPException(status_code=403, detail="MEDX military read capability required")


def require_clinician_board_access(principal: MedxWorkflowPrincipal) -> None:
    if principal.has_capability(MedxCapability.REVIEW):
        return
    raise HTTPException(status_code=403, detail="military_board_clinician_required")


def deny_commander_diagnosis_detail(principal: MedxWorkflowPrincipal) -> None:
    if is_commander_aggregate_role(principal):
        raise HTTPException(status_code=403, detail="commander_cannot_view_individual_diagnoses")


def require_commander_readiness(principal: MedxWorkflowPrincipal) -> None:
    if principal.has_capability(MedxCapability.OPERATIONAL_METRICS):
        return
    raise HTTPException(status_code=403, detail="military_readiness_commander_required")
