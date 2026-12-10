"""Operational care-team metrics — excludes research cohort and silent-pilot families."""

from __future__ import annotations

from datetime import datetime, timezone
from statistics import median
from typing import Any, Dict, List, Optional, Tuple

from src.medical.cohort.engine import apply_suppression
from src.medical.imaging_operational.models import MetricDefinition, MetricResult, OperationalEpisode
from src.medical.imaging_operational.policy import OperationalScorecardPolicy

UNASSIGNED_OWNERS = frozenset({"", "pool-unassigned"})


def _parse_ts(value: str) -> Optional[datetime]:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _minutes_between(start: str, end: str) -> Optional[float]:
    a, b = _parse_ts(start), _parse_ts(end)
    if a is None or b is None:
        return None
    if b < a:
        return None
    return (b - a).total_seconds() / 60.0


def _milestone(ep: OperationalEpisode, kind: str) -> Optional[str]:
    for m in ep.milestones:
        if m.kind == kind:
            return m.occurred_at
    return None


def _first_transition(ep: OperationalEpisode, action: str) -> Optional[str]:
    matches = [t for t in ep.transitions if t.action == action and not (t.paused)]
    if not matches:
        return None
    matches.sort(key=lambda t: t.occurred_at)
    return matches[0].occurred_at


def _metric_definition(policy: OperationalScorecardPolicy, metric_id: str) -> MetricDefinition:
    return MetricDefinition(
        metric_id=metric_id,
        formula=policy.metric_formula(metric_id),
        denominator_description=policy.metric_denominator(metric_id),
        time_window_days=policy.time_window_days,
        policy_version=policy.policy_version,
        unit=policy.metric_unit(metric_id),
        paused_handling="exclude_from_elapsed_numerator" if policy.paused_exclude_numerator else "include",
        missing_handling="exclude_numerator_include_denominator" if policy.missing_include_denominator else "exclude_both",
        unresolved_handling="open_at_snapshot_counts_overdue",
    )


def _workflow_totals(episodes: List[OperationalEpisode]) -> Dict[str, int]:
    elapsed = wait_intake = wait_recovery = 0
    for ep in episodes:
        for t in ep.transitions:
            elapsed += t.elapsed_workflow_ms
            wait_intake += t.wait_intake_ms
            wait_recovery += t.wait_recovery_ms
    return {
        "elapsed_workflow_ms": elapsed,
        "wait_source_intake_ms": wait_intake,
        "wait_system_recovery_ms": wait_recovery,
    }


def compute_time_to_acknowledgment(
    episodes: List[OperationalEpisode], policy: OperationalScorecardPolicy
) -> MetricResult:
    defn = _metric_definition(policy, "time_to_acknowledgment")
    gaps = sum(len(ep.coverage_gaps) for ep in episodes)
    samples: List[float] = []
    denom = 0
    for ep in episodes:
        if ep.coverage_gaps and "missing_ack_milestone" in ep.coverage_gaps:
            denom += 1
            continue
        opened = _milestone(ep, "obligation_opened") or ep.opened_at
        ack = _first_transition(ep, "acknowledge")
        denom += 1
        if ack is None:
            continue
        minutes = _minutes_between(opened, ack)
        if minutes is not None:
            samples.append(minutes)
    num = len(samples)
    headline = f"{median(samples):.1f}" if samples else None
    state = "complete" if num == denom and denom else ("partial" if num else "insufficient_data")
    limitation = None if num == denom else f"{denom - num} episodes missing acknowledge transition"
    return MetricResult(
        metric_id=defn.metric_id,
        numerator=float(num),
        denominator=float(denom),
        headline_value=headline,
        unit=defn.unit,
        completion_state=state,
        missing_data_limitation=limitation,
        coverage_gap_count=gaps,
        definition=defn,
        workflow_time_totals=_workflow_totals(episodes),
    )


def compute_transfer_acceptance_wait(
    episodes: List[OperationalEpisode], policy: OperationalScorecardPolicy
) -> MetricResult:
    defn = _metric_definition(policy, "time_awaiting_receiving_team_acceptance")
    samples: List[float] = []
    denom = 0
    for ep in episodes:
        for ref in ep.referrals:
            denom += 1
            if ref.cancelled_at and not ref.accepted_at:
                continue
            if not ref.accepted_at:
                continue
            minutes = _minutes_between(ref.proposed_at, ref.accepted_at)
            if minutes is not None:
                samples.append(minutes)
    num = len(samples)
    headline = f"{median(samples):.1f}" if samples else None
    return MetricResult(
        metric_id=defn.metric_id,
        numerator=float(num),
        denominator=float(denom),
        headline_value=headline,
        unit=defn.unit,
        completion_state="complete" if num and num == denom else "partial",
        missing_data_limitation=None if num == denom else f"{denom - num} referrals without acceptance timing",
        coverage_gap_count=0,
        definition=defn,
    )


def compute_overdue_follow_up(
    episodes: List[OperationalEpisode], policy: OperationalScorecardPolicy, *, snapshot_at: str
) -> MetricResult:
    defn = _metric_definition(policy, "overdue_follow_up")
    snap = _parse_ts(snapshot_at)
    overdue = 0
    open_denom = 0
    for ep in episodes:
        if ep.status in ("closed",):
            continue
        open_denom += 1
        due = _parse_ts(ep.due_at)
        if snap and due and due < snap:
            overdue += 1
    headline = f"{overdue}/{open_denom}" if open_denom else None
    return MetricResult(
        metric_id=defn.metric_id,
        numerator=float(overdue),
        denominator=float(open_denom),
        headline_value=headline,
        unit="ratio",
        completion_state="complete" if open_denom else "no_open_obligations",
        missing_data_limitation=None,
        coverage_gap_count=sum(1 for e in episodes if "missing_due_at" in e.coverage_gaps),
        definition=defn,
    )


def compute_reopen_frequency(
    episodes: List[OperationalEpisode], policy: OperationalScorecardPolicy
) -> MetricResult:
    defn = _metric_definition(policy, "reopen_frequency")
    reopens = sum(1 for ep in episodes for t in ep.transitions if t.action == "reopen")
    closed_den = sum(1 for ep in episodes if ep.closure_evidence)
    headline = f"{reopens}/{closed_den}" if closed_den else None
    return MetricResult(
        metric_id=defn.metric_id,
        numerator=float(reopens),
        denominator=float(closed_den),
        headline_value=headline,
        unit="ratio",
        completion_state="complete" if closed_den else "insufficient_data",
        missing_data_limitation=None if closed_den else "no verified closure evidence in window",
        coverage_gap_count=0,
        definition=defn,
    )


def compute_unassigned_work(
    episodes: List[OperationalEpisode], policy: OperationalScorecardPolicy
) -> MetricResult:
    defn = _metric_definition(policy, "unassigned_work")
    unassigned = sum(1 for ep in episodes if ep.accountable_owner_id in UNASSIGNED_OWNERS)
    denom = len(episodes)
    headline = str(unassigned)
    return MetricResult(
        metric_id=defn.metric_id,
        numerator=float(unassigned),
        denominator=float(denom),
        headline_value=headline,
        unit="count",
        completion_state="complete",
        missing_data_limitation=None,
        coverage_gap_count=0,
        definition=defn,
    )


def compute_response_review_delay(
    episodes: List[OperationalEpisode], policy: OperationalScorecardPolicy
) -> MetricResult:
    defn = _metric_definition(policy, "response_review_delay")
    samples: List[float] = []
    denom = 0
    for ep in episodes:
        for ex in ep.patient_exchanges:
            if ex.direction != "patient_response_received":
                continue
            denom += 1
            reviewed = ex.reviewed_at or _first_transition(ep, "patient_response_reviewed")
            if not reviewed:
                continue
            minutes = _minutes_between(ex.occurred_at, reviewed)
            if minutes is not None:
                samples.append(minutes)
    num = len(samples)
    headline = f"{median(samples):.1f}" if samples else None
    return MetricResult(
        metric_id=defn.metric_id,
        numerator=float(num),
        denominator=float(denom),
        headline_value=headline,
        unit=defn.unit,
        completion_state="complete" if denom and num == denom else "partial",
        missing_data_limitation=None if num == denom else f"{denom - num} responses awaiting review timing",
        coverage_gap_count=0,
        definition=defn,
    )


def compute_duplicate_obligations(
    episodes: List[OperationalEpisode], policy: OperationalScorecardPolicy
) -> MetricResult:
    defn = _metric_definition(policy, "duplicate_obligations")
    keys: Dict[str, int] = {}
    for ep in episodes:
        keys[ep.logical_obligation_key] = keys.get(ep.logical_obligation_key, 0) + 1
    dup_keys = sum(1 for c in keys.values() if c > 1)
    distinct = len(keys)
    headline = f"{dup_keys}/{distinct}" if distinct else None
    return MetricResult(
        metric_id=defn.metric_id,
        numerator=float(dup_keys),
        denominator=float(distinct),
        headline_value=headline,
        unit="ratio",
        completion_state="complete" if distinct else "insufficient_data",
        missing_data_limitation=None,
        coverage_gap_count=0,
        definition=defn,
    )


def compute_all_metrics(
    episodes: List[OperationalEpisode],
    *,
    policy: OperationalScorecardPolicy,
    snapshot_at: str,
) -> List[MetricResult]:
    return [
        compute_time_to_acknowledgment(episodes, policy),
        compute_transfer_acceptance_wait(episodes, policy),
        compute_overdue_follow_up(episodes, policy, snapshot_at=snapshot_at),
        compute_reopen_frequency(episodes, policy),
        compute_unassigned_work(episodes, policy),
        compute_response_review_delay(episodes, policy),
        compute_duplicate_obligations(episodes, policy),
    ]


def apply_metric_suppression(
    metrics: List[MetricResult], *, threshold: int, beyond_team_breakdown: bool
) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Reuse cohort small-cell suppression for owner-level breakdowns released past care team."""
    serialized = [m.to_dict() for m in metrics]
    if not beyond_team_breakdown:
        return serialized, []
    agg = {f"count_{m.metric_id}": int(m.numerator) for m in metrics}
    denom = max(int(m.denominator) for m in metrics) if metrics else 0
    suppressed_payload, suppressed_keys = apply_suppression(agg, denominator=denom, threshold=threshold)
    for item in serialized:
        key = f"count_{item['metric_id']}"
        if key in suppressed_keys:
            item["headline_value"] = "suppressed"
            item["suppression_reason"] = "small_cell_policy"
    return serialized, suppressed_keys