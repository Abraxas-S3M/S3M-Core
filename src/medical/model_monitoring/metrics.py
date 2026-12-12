"""Compute monitoring metrics and population stability index on synthetic gateway traffic."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional, Sequence


@dataclass(frozen=True)
class GatewayObservation:
    model_id: str
    task_id: str
    decision: str
    reason: str
    latency_ms: int
    input_tokens: int
    age_band: str = "unspecified"
    sex: str = "unspecified"
    language: str = "en"


def _rate(numerator: int, denominator: int) -> float:
    if denominator <= 0:
        return 0.0
    return numerator / denominator


def percentile(values: Sequence[int], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(int(v) for v in values)
    idx = min(len(ordered) - 1, max(0, int(math.ceil(pct / 100.0 * len(ordered))) - 1))
    return float(ordered[idx])


def population_stability_index(
    expected: Mapping[str, float],
    observed_counts: Mapping[str, int],
) -> float:
    """PSI across cohort categories — engineering baseline from configs/medical/model_monitoring.yaml."""
    total = sum(int(v) for v in observed_counts.values())
    if total <= 0:
        return 0.0
    psi = 0.0
    for key, exp_share in expected.items():
        act_share = observed_counts.get(key, 0) / total
        if act_share <= 0.0:
            act_share = 1e-6
        e_share = float(exp_share)
        if e_share <= 0.0:
            e_share = 1e-6
        psi += (act_share - e_share) * math.log(act_share / e_share)
    return float(max(0.0, psi))


def subgroup_slice_metrics(observations: Sequence[GatewayObservation], field: str) -> Dict[str, Any]:
    buckets: Dict[str, List[GatewayObservation]] = {}
    for obs in observations:
        key = str(getattr(obs, field, "unspecified"))
        buckets.setdefault(key, []).append(obs)
    out: Dict[str, Any] = {}
    for key, items in buckets.items():
        out[key] = summarize_observations(items)
    return out


def summarize_observations(
    observations: Sequence[GatewayObservation],
    *,
    expected_cohort: Optional[Mapping[str, float]] = None,
    age_field_expected: Optional[Mapping[str, float]] = None,
) -> Dict[str, Any]:
    count = len(observations)
    if count == 0:
        return {
            "sample_count": 0,
            "abstention_rate": 0.0,
            "citation_failure_rate": 0.0,
            "latency_p95_ms": 0.0,
            "population_stability_index": 0.0,
        }
    abstentions = sum(1 for o in observations if o.decision == "abstained")
    citation_failures = sum(
        1 for o in observations if o.decision == "abstained" and o.reason == "citation_mismatch"
    )
    latencies = [o.latency_ms for o in observations]
    age_counts: Dict[str, int] = {}
    for obs in observations:
        age_counts[obs.age_band] = age_counts.get(obs.age_band, 0) + 1
    psi = 0.0
    if age_field_expected:
        psi = population_stability_index(age_field_expected, age_counts)
    return {
        "sample_count": count,
        "abstention_rate": _rate(abstentions, count),
        "citation_failure_rate": _rate(citation_failures, count),
        "latency_p95_ms": percentile(latencies, 95.0),
        "population_stability_index": psi,
    }


def thresholds_breached(
    summary: Mapping[str, Any],
    *,
    thresholds: Mapping[str, Any],
    reject_rate: float,
) -> List[str]:
    breached: List[str] = []
    min_samples = int(thresholds.get("min_samples_before_enforce", 5))
    if int(summary.get("sample_count", 0)) < min_samples:
        return breached
    metric_thresholds = thresholds if "abstention_rate_max" in thresholds else thresholds.get("metrics", {})
    if float(summary.get("abstention_rate", 0.0)) > float(metric_thresholds.get("abstention_rate_max", 1.0)):
        breached.append("abstention_rate")
    if float(summary.get("citation_failure_rate", 0.0)) > float(
        metric_thresholds.get("citation_failure_rate_max", 1.0)
    ):
        breached.append("citation_failure_rate")
    if reject_rate > float(metric_thresholds.get("clinician_reject_rate_max", 1.0)):
        breached.append("clinician_reject_rate")
    if float(summary.get("latency_p95_ms", 0.0)) > float(metric_thresholds.get("latency_p95_ms_max", 10**9)):
        breached.append("latency_p95")
    drift_cfg = thresholds.get("drift") if isinstance(thresholds.get("drift"), dict) else {}
    psi_max = float(drift_cfg.get("population_stability_index_max", 1.0))
    if float(summary.get("population_stability_index", 0.0)) > psi_max:
        breached.append("population_stability_index")
    return breached
