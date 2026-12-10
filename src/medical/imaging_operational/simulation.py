"""Controlled synthetic schedule — compare team coverage scenarios (labeled simulation)."""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from src.medical.imaging_operational.metrics import compute_all_metrics
from src.medical.imaging_operational.models import OperationalEpisode
from src.medical.imaging_operational.policy import OperationalScorecardPolicy

SIMULATION_LABEL = "SIMULATION_SYNTHETIC_COVERAGE_COMPARISON"


def _parse_ts(value: str) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _apply_coverage_profile(episodes: List[OperationalEpisode], profile: str) -> List[OperationalEpisode]:
    """Shift delays and unassigned counts based on synthetic staffing coverage."""
    cloned = deepcopy(episodes)
    if profile == "full_coverage":
        return cloned
    if profile != "reduced_coverage":
        raise ValueError(f"unknown coverage profile: {profile}")
    for ep in cloned:
        if ep.episode_id.endswith("-unassigned"):
            ep.accountable_owner_id = "pool-unassigned"
        for t in ep.transitions:
            if t.action in ("acknowledge", "patient_response_reviewed") and not t.paused:
                t.elapsed_workflow_ms = int(t.elapsed_workflow_ms * 1.75)
        for ref in ep.referrals:
            if ref.accepted_at:
                ts = _parse_ts(ref.accepted_at)
                if ts:
                    ref.accepted_at = (ts + timedelta(hours=6)).isoformat().replace("+00:00", "Z")
    return cloned


def run_coverage_simulation(
    episodes: List[OperationalEpisode],
    *,
    policy: OperationalScorecardPolicy,
    snapshot_at: str,
) -> Dict[str, Any]:
    baseline_eps = _apply_coverage_profile(episodes, "full_coverage")
    stressed_eps = _apply_coverage_profile(episodes, "reduced_coverage")
    baseline_metrics = compute_all_metrics(baseline_eps, policy=policy, snapshot_at=snapshot_at)
    stressed_metrics = compute_all_metrics(stressed_eps, policy=policy, snapshot_at=snapshot_at)
    stressed_by_id = {m.metric_id: m for m in stressed_metrics}

    delay_changes: List[Dict[str, Any]] = []
    for base in baseline_metrics:
        st = stressed_by_id.get(base.metric_id)
        if st is None:
            continue
        if base.unit == "minutes" and base.headline_value and st.headline_value:
            delay_changes.append(
                {
                    "metric_id": base.metric_id,
                    "baseline_minutes": base.headline_value,
                    "stressed_minutes": st.headline_value,
                }
            )

    def _open_unresolved(eps: List[OperationalEpisode]) -> int:
        return sum(1 for e in eps if e.status != "closed")

    workload = {
        "baseline_open": _open_unresolved(baseline_eps),
        "stressed_open": _open_unresolved(stressed_eps),
        "baseline_unassigned": sum(1 for e in baseline_eps if e.accountable_owner_id in ("", "pool-unassigned")),
        "stressed_unassigned": sum(1 for e in stressed_eps if e.accountable_owner_id in ("", "pool-unassigned")),
    }

    return {
        "simulation_label": SIMULATION_LABEL,
        "synthetic_only": True,
        "work_mix": "same_recorded_episodes_prompt_52_55",
        "profiles": ["full_coverage", "reduced_coverage"],
        "observed_delay_changes": delay_changes,
        "unresolved_work": workload,
        "baseline_metrics": [m.to_dict() for m in baseline_metrics],
        "stressed_metrics": [m.to_dict() for m in stressed_metrics],
    }