"""Map hospital launch session to MedxWorkflowPrincipal — grants from Prompt 45 only."""

from __future__ import annotations

from src.medical.workflow.capabilities import normalize_capabilities
from src.medical.workflow.hospital_launch.config import load_clinician_grants
from src.medical.workflow.hospital_launch.models import VerifiedLaunchContext
from src.medical.workflow.principal import MedxWorkflowPrincipal


def principal_from_launch_context(ctx: VerifiedLaunchContext) -> MedxWorkflowPrincipal:
    grants = load_clinician_grants().get(ctx.clinician_id)
    if grants is None or grants.revoked:
        raise PermissionError("clinician_not_authorized")
    if ctx.site_id not in grants.site_ids:
        raise PermissionError("site_not_authorized")
    if ctx.patient_id not in grants.patient_grants:
        raise PermissionError("patient_not_granted")
    caps = normalize_capabilities(grants.capabilities)
    if not caps:
        raise PermissionError("missing_capabilities")
    return MedxWorkflowPrincipal(
        actor_id=ctx.clinician_id,
        tenant_id=ctx.tenant_id,
        capabilities=caps,
        patient_grants=frozenset(grants.patient_grants),
        source_grants=frozenset(grants.source_grants),
        auth_source="medx_hospital_launch",
    )