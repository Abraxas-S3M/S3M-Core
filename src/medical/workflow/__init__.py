"""MEDX workflow entry — server-derived principals; synthetic demo fixtures only on /workflow/demo."""

from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.principal import MedxWorkflowPrincipal

__all__ = ["MedxCapability", "MedxWorkflowPrincipal"]