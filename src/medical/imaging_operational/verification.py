"""Verify displayed scorecard totals against underlying workflow transitions."""

from __future__ import annotations

from typing import Any, Dict, List

from src.medical.imaging_operational.metrics import compute_all_metrics
from src.medical.imaging_operational.models import OperationalEpisode
from src.medical.imaging_operational.policy import OperationalScorecardPolicy


def transition_action_counts(episodes: List[OperationalEpisode]) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    for ep in episodes:
        for t in ep.transitions:
            counts[t.action] = counts.get(t.action, 0) + 1
    return counts


def verify_scorecard_against_transitions(
    scorecard: Dict[str, Any],
    episodes: List[OperationalEpisode],
    *,
    policy: OperationalScorecardPolicy,
    snapshot_at: str,
) -> Dict[str, Any]:
    """Recompute metrics and compare numerators/denominators to persisted scorecard body."""
    expected = compute_all_metrics(episodes, policy=policy, snapshot_at=snapshot_at)
    expected_by_id = {m.metric_id: m for m in expected}
    mismatches: List[Dict[str, Any]] = []
    for item in scorecard.get("metrics") or []:
        mid = str(item.get("metric_id"))
        exp = expected_by_id.get(mid)
        if exp is None:
            mismatches.append({"metric_id": mid, "error": "unknown_metric"})
            continue
        if float(item.get("numerator", -1)) != exp.numerator or float(item.get("denominator", -1)) != exp.denominator:
            mismatches.append(
                {
                    "metric_id": mid,
                    "stored": (item.get("numerator"), item.get("denominator")),
                    "recomputed": (exp.numerator, exp.denominator),
                }
            )
    transition_totals = transition_action_counts(episodes)
    stored_wf = scorecard.get("workflow_time_totals") or {}
    recomputed_wf = expected[0].workflow_time_totals if expected else {}
    wf_match = all(
        int(stored_wf.get(k, 0)) == int(recomputed_wf.get(k, 0))
        for k in ("elapsed_workflow_ms", "wait_source_intake_ms", "wait_system_recovery_ms")
    )
    return {
        "verified": not mismatches and wf_match,
        "mismatches": mismatches,
        "transition_action_counts": transition_totals,
        "workflow_time_match": wf_match,
    }