"""Map IdP groups and claims to server-derived MEDX grants."""

from __future__ import annotations

from typing import Any, List, Mapping, Optional

from src.medical.identity.config import IdentityPolicy, RoleMappingRule, load_identity_policy
from src.medical.workflow.principal import MedxWorkflowPrincipal, principal_from_mapping


def _claim_groups(claims: Mapping[str, Any]) -> List[str]:
    groups = claims.get("groups")
    if isinstance(groups, str):
        return [groups]
    if isinstance(groups, (list, tuple)):
        return [str(g) for g in groups]
    roles = claims.get("roles")
    if isinstance(roles, (list, tuple)):
        return [str(r) for r in roles]
    return []


def _actor_from_claims(claims: Mapping[str, Any], claim_name: str) -> str:
    key = (claim_name or "sub").strip()
    for candidate in (key, "sub", "preferred_username", "upn", "email"):
        raw = claims.get(candidate)
        if raw is not None and str(raw).strip():
            return str(raw).strip()
    return ""


def match_role_rule(rule: RoleMappingRule, groups_lower: set[str]) -> bool:
    if not rule.match_groups:
        return False
    return bool(groups_lower & rule.match_groups)


def principal_from_claims(
    claims: Mapping[str, Any],
    *,
    auth_source: str,
    policy: Optional[IdentityPolicy] = None,
) -> Optional[MedxWorkflowPrincipal]:
    pol = policy or load_identity_policy()
    groups_lower = {g.strip().lower() for g in _claim_groups(claims) if str(g).strip()}
    for rule in pol.role_mappings:
        if not match_role_rule(rule, groups_lower):
            continue
        actor_id = _actor_from_claims(claims, rule.actor_id_from_claim)
        if not actor_id:
            continue
        mapping = {
            "tenant_id": rule.tenant_id,
            "capabilities": [c.value for c in rule.capabilities],
            "patient_grants": sorted(rule.patient_grants),
            "source_grants": sorted(rule.source_grants),
        }
        principal = principal_from_mapping(actor_id, mapping, auth_source=auth_source)
        if principal is not None:
            return principal
    return None


def merge_patient_grants(
    principal: MedxWorkflowPrincipal,
    extra_patients: frozenset[str],
) -> MedxWorkflowPrincipal:
    if not extra_patients:
        return principal
    merged = frozenset(set(principal.patient_grants) | set(extra_patients))
    return MedxWorkflowPrincipal(
        actor_id=principal.actor_id,
        tenant_id=principal.tenant_id,
        capabilities=principal.capabilities,
        patient_grants=merged,
        source_grants=principal.source_grants,
        auth_source=principal.auth_source,
        access_grant_ids=principal.access_grant_ids,
    )
