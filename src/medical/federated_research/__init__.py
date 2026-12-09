"""Local multi-site federated research rehearsal — aggregates and provenance only at the coordinator."""

from src.medical.federated_research.coordinator import FederatedResearchCoordinator
from src.medical.federated_research.site_executor import FederatedSiteExecutor

__all__ = ["FederatedResearchCoordinator", "FederatedSiteExecutor"]