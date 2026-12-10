"""Build and persist MEDX imaging operational scorecards with historical retention on recalculation."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from src.medical.imaging_operational.authz import (
    filter_episodes_for_principal,
    release_breakdown_beyond_team,
)
from src.medical.imaging_operational.constants import METRIC_FAMILY, SERVICE_LINE_ID, SYNTHETIC_OPERATIONAL_LABEL
from src.medical.imaging_operational.episode_store import ImagingOperationalStore
from src.medical.imaging_operational.metrics import apply_metric_suppression, compute_all_metrics
from src.medical.imaging_operational.models import OperationalEpisode
from src.medical.imaging_operational.policy import OperationalScorecardPolicy, load_operational_scorecard_policy
from src.medical.imaging_operational.recorded_bundle import load_recorded_episodes_fixture
from src.medical.imaging_operational.verification import verify_scorecard_against_transitions
from src.medical.workflow.principal import MedxWorkflowPrincipal


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ImagingOperationalScorecardService:
    def __init__(
        self,
        store: ImagingOperationalStore,
        *,
        policy: Optional[OperationalScorecardPolicy] = None,
    ) -> None:
        self._store = store
        self._policy = policy or load_operational_scorecard_policy()

    def bootstrap_recorded_episodes(self) -> int:
        episodes = load_recorded_episodes_fixture()
        return self._store.upsert_episodes(episodes)

    def build_team_scorecard(
        self,
        principal: MedxWorkflowPrincipal,
        *,
        care_team_id: Optional[str] = None,
        snapshot_at: Optional[str] = None,
        supersede_run_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        all_eps = self._store.list_episodes(service_line_id=SERVICE_LINE_ID)
        if not all_eps:
            self.bootstrap_recorded_episodes()
            all_eps = self._store.list_episodes(service_line_id=SERVICE_LINE_ID)

        scoped = filter_episodes_for_principal(all_eps, principal, requested_team_id=care_team_id)
        snap = snapshot_at or (scoped[0].snapshot_at if scoped else _utc_now())
        team = care_team_id or scoped[0].care_team_id if scoped else ""

        metrics = compute_all_metrics(scoped, policy=self._policy, snapshot_at=snap)
        beyond_team = release_breakdown_beyond_team(principal)
        metric_rows, suppressed = apply_metric_suppression(
            metrics, threshold=self._policy.suppression_threshold, beyond_team_breakdown=beyond_team
        )

        coverage_incomplete = any(m.coverage_gap_count for m in metrics) or any(
            g for ep in scoped for g in ep.coverage_gaps
        )

        body: Dict[str, Any] = {
            "run_id": f"op-score-{uuid.uuid4().hex[:12]}",
            "synthetic_label": SYNTHETIC_OPERATIONAL_LABEL,
            "metric_family": METRIC_FAMILY,
            "excluded_families": sorted(self._policy.excluded_families),
            "service_line_id": SERVICE_LINE_ID,
            "care_team_id": team,
            "snapshot_at": snap,
            "policy_version": self._policy.policy_version,
            "time_window_days": self._policy.time_window_days,
            "episode_count": len(scoped),
            "metrics": metric_rows,
            "coverage": {
                "incomplete_data_visible": coverage_incomplete,
                "episode_coverage_gaps": [g for ep in scoped for g in ep.coverage_gaps],
                "suppressed_breakdown_keys": suppressed,
            },
            "workflow_time_totals": metrics[0].workflow_time_totals if metrics else {},
            "distinction_note": (
                "Operational care-team metrics only; excludes research cohort aggregates and silent-pilot shadow eval."
            ),
        }

        verify = verify_scorecard_against_transitions(body, scoped, policy=self._policy, snapshot_at=snap)
        body["verification"] = verify

        self._store.save_scorecard_run(body, supersede_run_id=supersede_run_id)
        return body

    def episode_detail(
        self, principal: MedxWorkflowPrincipal, episode_id: str
    ) -> Optional[Dict[str, Any]]:
        from src.medical.imaging_operational.authz import can_view_episode_detail

        eps = self._store.list_episodes(service_line_id=SERVICE_LINE_ID)
        match = next((e for e in eps if e.episode_id == episode_id), None)
        if match is None:
            return None
        if not can_view_episode_detail(match, principal):
            return None
        return match.to_dict()

    def list_scorecard_history(self, principal: MedxWorkflowPrincipal) -> List[Dict[str, Any]]:
        from src.medical.imaging_operational.authz import actor_care_team_scope

        care_team = actor_care_team_scope(principal)
        if not care_team:
            return []
        return self._store.list_scorecard_runs(care_team_id=care_team, include_superseded=True)