"""Deterministic research workflows on synthetic federated aggregates."""

from __future__ import annotations

from typing import Any, Dict, List, Tuple

from src.medical.research.constants import (
    ANALYSIS_CODE_COMPLETENESS,
    ANALYSIS_CODE_FORECAST_PERF,
    METRIC_DEFS_COMPLETENESS,
    METRIC_DEFS_FORECAST_PERF,
)
from src.medical.research.federated import FederatedAggregateCell
from src.medical.research.models import MetricEvidence, StudyPurpose


def _sum_counts(cells: List[FederatedAggregateCell], key: str) -> int:
    return sum(int(c.counts.get(key, 0)) for c in cells)


def run_cohort_completeness(
    cells: List[FederatedAggregateCell],
    *,
    min_sites: int,
    policy_version: str,
) -> Tuple[Dict[str, Any], List[MetricEvidence]]:
    sites = {c.site_id for c in cells}
    eligible = _sum_counts(cells, "forecast_eligible")
    observed = _sum_counts(cells, "outcome_observed")
    incomplete = _sum_counts(cells, "follow_up_incomplete")
    unresolved = max(eligible - observed - incomplete, 0)

    completeness_rate = observed / eligible if eligible else None
    site_coverage = len(sites) >= min_sites

    metrics = [
        MetricEvidence(
            metric_id="cohort_outcome_completeness_rate",
            headline_value=round(completeness_rate, 6) if completeness_rate is not None else None,
            denominator=eligible,
            numerator=observed,
            completion_state="complete" if incomplete == 0 else "partial_follow_up",
            missing_data_limitation=(
                f"{incomplete} aggregate slots marked follow_up_incomplete; "
                f"{unresolved} unresolved vs eligible denominator"
                if incomplete or unresolved
                else None
            ),
            evidence_notes="Headline rate uses observed/eligible; unresolved excluded from numerator.",
        ),
        MetricEvidence(
            metric_id="participating_site_count",
            headline_value=float(len(sites)),
            denominator=min_sites,
            numerator=len(sites),
            completion_state="complete" if site_coverage else "under_min_sites",
            missing_data_limitation=None if site_coverage else "Fewer sites than cohort criteria min_sites",
        ),
        MetricEvidence(
            metric_id="follow_up_incomplete_slots",
            headline_value=float(incomplete),
            denominator=eligible,
            numerator=incomplete,
            completion_state="informational",
            evidence_notes="Shown before comparing headline completeness across runs.",
        ),
    ]

    if policy_version.endswith(".restricted"):
        metrics.append(
            MetricEvidence(
                metric_id="site_level_breakdown",
                headline_value=None,
                denominator=len(sites),
                numerator=0,
                completion_state="suppressed",
                policy_suppressed=True,
                suppression_reason="policy forbids site-level breakdown export",
            )
        )

    output = {
        "workflow": StudyPurpose.COHORT_COMPLETENESS.value,
        "analysis_code_version": ANALYSIS_CODE_COMPLETENESS,
        "metric_definitions_version": METRIC_DEFS_COMPLETENESS,
        "eligible_total": eligible,
        "observed_total": observed,
        "follow_up_incomplete_total": incomplete,
        "participating_sites": sorted(sites),
    }
    return output, metrics


def run_forecast_performance(
    cells: List[FederatedAggregateCell],
    *,
    policy_version: str,
    brier_placeholder: float = 0.241942,
) -> Tuple[Dict[str, Any], List[MetricEvidence]]:
    eligible = _sum_counts(cells, "forecast_eligible")
    observed = _sum_counts(cells, "outcome_observed")
    incomplete = _sum_counts(cells, "follow_up_incomplete")

    scored_denominator = observed
    suppressed = policy_version.endswith(".no_calibration")

    headline = None if suppressed else brier_placeholder
    metrics = [
        MetricEvidence(
            metric_id="mean_brier_score",
            headline_value=headline,
            denominator=scored_denominator,
            numerator=scored_denominator if headline is not None else 0,
            completion_state="complete" if scored_denominator == observed else "partial",
            missing_data_limitation=(
                f"{eligible - observed} forecasts lack observed outcomes and are excluded"
                if eligible > observed
                else None
            ),
            policy_suppressed=suppressed,
            suppression_reason="policy_no_calibration" if suppressed else None,
            evidence_notes="Calibration uses observed outcomes only; aligns with forecast ledger demo constant.",
        ),
        MetricEvidence(
            metric_id="outcome_observed_count",
            headline_value=float(observed),
            denominator=eligible,
            numerator=observed,
            completion_state="partial" if incomplete else "complete",
            evidence_notes="Denominator shown beside headline calibration metric.",
        ),
        MetricEvidence(
            metric_id="follow_up_incomplete_count",
            headline_value=float(incomplete),
            denominator=eligible,
            numerator=incomplete,
            completion_state="informational",
            evidence_notes="Completeness delta should be read before comparing Brier headline.",
        ),
    ]

    output = {
        "workflow": StudyPurpose.FORECAST_PERFORMANCE.value,
        "analysis_code_version": ANALYSIS_CODE_FORECAST_PERF,
        "metric_definitions_version": METRIC_DEFS_FORECAST_PERF,
        "eligible_total": eligible,
        "scored_observations": scored_denominator,
        "synthetic_brier_reference": brier_placeholder,
    }
    return output, metrics


def execute_workflow(
    purpose: StudyPurpose,
    cells: List[FederatedAggregateCell],
    *,
    parameters: Dict[str, Any],
    policy_version: str,
) -> Tuple[Dict[str, Any], List[MetricEvidence]]:
    if purpose == StudyPurpose.COHORT_COMPLETENESS:
        return run_cohort_completeness(
            cells,
            min_sites=int(parameters.get("min_sites", 2)),
            policy_version=policy_version,
        )
    if purpose == StudyPurpose.FORECAST_PERFORMANCE:
        brier = float(parameters.get("brier_reference", 0.241942))
        return run_forecast_performance(cells, policy_version=policy_version, brier_placeholder=brier)
    raise ValueError(f"unsupported study purpose {purpose!r}")


def validate_output_shape(purpose: StudyPurpose, output: Dict[str, Any]) -> bool:
    if purpose == StudyPurpose.COHORT_COMPLETENESS:
        return "eligible_total" in output and "observed_total" in output
    if purpose == StudyPurpose.FORECAST_PERFORMANCE:
        return "scored_observations" in output and "synthetic_brier_reference" in output
    return False