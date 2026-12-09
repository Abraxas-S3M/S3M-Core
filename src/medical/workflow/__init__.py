"""MEDX workflow entry — principals, demo fixtures, and patient change brief."""

from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.change_brief_service import MedxChangeBriefService, get_medx_change_brief_service
from src.medical.workflow.constants import COMPARATOR_VERSION
from src.medical.workflow.handoff import (
    ACCEPT_SOURCE_REVISION_ROUTE,
    MARK_BRIEF_READ_ROUTE,
    PATIENT_CHANGES_ROUTE,
)
from src.medical.workflow.principal import MedxWorkflowPrincipal

__all__ = [
    "ACCEPT_SOURCE_REVISION_ROUTE",
    "COMPARATOR_VERSION",
    "MARK_BRIEF_READ_ROUTE",
    "PATIENT_CHANGES_ROUTE",
    "MedxCapability",
    "MedxChangeBriefService",
    "MedxWorkflowPrincipal",
    "get_medx_change_brief_service",
]