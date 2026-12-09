"""MEDX research workspace — versioned synthetic study runs under purpose-bound authorization."""

from src.medical.research.service import MedxResearchWorkspaceService, get_medx_research_service

__all__ = ["MedxResearchWorkspaceService", "get_medx_research_service"]