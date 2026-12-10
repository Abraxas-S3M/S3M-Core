"""Bridge domain principals onto MedxWorkflowPrincipal for lifecycle evaluation."""

from __future__ import annotations

from src.medical.pet.principal import MedxPrincipal
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.principal import MedxWorkflowPrincipal


def workflow_principal_from_pet(
    principal: MedxPrincipal,
    *,
    capabilities: frozenset[MedxCapability] | None = None,
    access_grant_ids: frozenset[str] | None = None,
) -> MedxWorkflowPrincipal:
    caps = capabilities or frozenset({MedxCapability.READ})
    grants = access_grant_ids if access_grant_ids is not None else frozenset()
    patients = principal.allowed_patient_ids if principal.allowed_patient_ids else frozenset({"*"})
    return MedxWorkflowPrincipal(
        actor_id=principal.actor_id,
        tenant_id=principal.tenant_id,
        capabilities=caps,
        patient_grants=patients,
        source_grants=frozenset({"*"}),
        auth_source="medx_lifecycle_bridge",
        access_grant_ids=grants,
    )