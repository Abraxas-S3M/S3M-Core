"""MEDX molecular hypothesis lab — CellGemma, scGPT, Boltz research workflows isolated from care."""

from src.medical.research_lab.firewall import (
    CareSurface,
    ResearchLabFirewallError,
    assert_care_safe_payload,
)
from src.medical.research_lab.models import ExperimentSpec, ResearchLabOutputRecord
from src.medical.research_lab.service import ResearchLabService, get_research_lab_service

__all__ = [
    "CareSurface",
    "ExperimentSpec",
    "ResearchLabFirewallError",
    "ResearchLabOutputRecord",
    "ResearchLabService",
    "assert_care_safe_payload",
    "get_research_lab_service",
]
