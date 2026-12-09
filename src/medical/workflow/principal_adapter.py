"""Map server-derived MedxWorkflowPrincipal onto domain principals — grants stay server-side."""

from __future__ import annotations

from typing import Optional

from src.medical.pet.principal import MedxPrincipal
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.principal import MedxWorkflowPrincipal


def follow_up_role_hint(principal: MedxWorkflowPrincipal, requested_role: Optional[str]) -> str:
    """Compatibility filter role for follow-up inbox; never widens server-derived grants."""
    hint = (requested_role or "").strip().lower()
    if principal.has_capability(MedxCapability.REVIEW) or principal.has_capability(
        MedxCapability.ASSIGNMENT
    ):
        base = "clinician"
    elif hint in ("auditor", "medx_demo"):
        if principal.has_capability(MedxCapability.READ):
            return hint
        return "clinician"
    else:
        base = "auditor" if principal.has_capability(MedxCapability.READ) else "clinician"
    if hint in ("clinician", "auditor", "medx_demo") and hint != base:
        return base
    return hint or base


def to_pet_principal(
    principal: MedxWorkflowPrincipal,
    *,
    role_hint: Optional[str] = None,
) -> MedxPrincipal:
    return MedxPrincipal(
        tenant_id=principal.tenant_id,
        actor_id=principal.actor_id,
        allowed_patient_ids=principal.patient_grants,
        role=follow_up_role_hint(principal, role_hint),
    )