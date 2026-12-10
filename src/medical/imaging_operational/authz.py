"""Authorization scope for operational aggregates — drill-down requires patient grant."""

from __future__ import annotations

from typing import List, Optional

from src.medical.imaging_operational.models import OperationalEpisode
from src.medical.workflow.principal import MedxWorkflowPrincipal


class OperationalScopeError(PermissionError):
    pass


def actor_care_team_scope(principal: MedxWorkflowPrincipal) -> Optional[str]:
    """Fixture principals declare operational_care_team_id in fixture_registry mappings."""
    from src.medical.workflow.fixture_registry import fixture_operational_care_team

    team = fixture_operational_care_team(principal.actor_id)
    if team:
        return team
    if principal.tenant_id == "synthetic-tenant-a" and principal.actor_id.startswith("care-team"):
        return "imaging-followup-alpha"
    return None


def filter_episodes_for_principal(
    episodes: List[OperationalEpisode],
    principal: MedxWorkflowPrincipal,
    *,
    requested_team_id: Optional[str] = None,
) -> List[OperationalEpisode]:
    authorized_team = actor_care_team_scope(principal)
    if requested_team_id and authorized_team and requested_team_id != authorized_team:
        raise OperationalScopeError("requested care team outside authorization scope")
    team = requested_team_id or authorized_team
    if team is None:
        raise OperationalScopeError("no care team scope for operational dashboard")
    return [ep for ep in episodes if ep.care_team_id == team]


def can_view_episode_detail(episode: OperationalEpisode, principal: MedxWorkflowPrincipal) -> bool:
    """Drill-down limited to authorized case view — patient grant required."""
    if not principal.allows_patient(episode.patient_ref):
        return False
    team = actor_care_team_scope(principal)
    if team and episode.care_team_id != team:
        return False
    return True


def release_breakdown_beyond_team(principal: MedxWorkflowPrincipal) -> bool:
    """Wider breakdowns trigger suppression rules from cohort policy."""
    from src.medical.workflow.capabilities import MedxCapability

    return principal.has_capability(MedxCapability.OPERATIONAL_METRICS)