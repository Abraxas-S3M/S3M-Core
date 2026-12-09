"""Local cohort compiler and executor — deterministic, no SQL, site-local synthetic cases only."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from src.medical.cohort.errors import MedxCohortProfileError
from src.medical.cohort.models import (
    CaseClassification,
    CohortDefinitionBody,
    CohortRunResult,
)
from src.medical.cohort.policy import CohortPolicy, load_cohort_policy
from src.medical.cohort.query_dsl import compile_query_digest, eval_expr, eval_rules
from src.medical.cohort.synthetic_datasets import SyntheticSiteSnapshot, get_synthetic_site


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def apply_suppression(
    aggregates: Dict[str, Any],
    *,
    denominator: int,
    threshold: int,
) -> tuple[Dict[str, Any], List[str]]:
    """Small-cell suppression: hide raw counts below threshold."""
    out = dict(aggregates)
    suppressed: List[str] = []
    for key, value in list(out.items()):
        if key.startswith("count_") and isinstance(value, int) and 0 < value < threshold:
            out[key] = "suppressed"
            suppressed.append(key)
    if 0 < denominator < threshold:
        out["denominator_report"] = "suppressed"
        suppressed.append("denominator_report")
    else:
        out["denominator_report"] = denominator
    return out, suppressed


def execute_cohort_local(
    *,
    body: CohortDefinitionBody,
    site_id: str,
    data_checkpoint_id: str,
    compatible_data_profile_version: str,
    temporal_cutoff_days: Optional[int] = None,
    policy: CohortPolicy | None = None,
) -> CohortRunResult:
    """Evaluate cohort against committed site snapshot; patient rows never leave site envelope."""
    pol = policy or load_cohort_policy()
    snapshot = get_synthetic_site(site_id)
    if snapshot.data_checkpoint_id != data_checkpoint_id:
        raise MedxCohortProfileError("data_checkpoint_id does not match committed site snapshot")
    if snapshot.data_profile_version != compatible_data_profile_version:
        raise MedxCohortProfileError(
            f"definition profile {compatible_data_profile_version!r} incompatible with site "
            f"{snapshot.data_profile_version!r}"
        )

    query = body.declarative_query
    compile_query_digest(query)
    index_concept = body.approved_event.concept_id

    classifications: List[CaseClassification] = []
    eligible_cases: List[Dict[str, Any]] = []
    incomplete_follow_up = 0
    missing_counts: Dict[str, int] = {}

    inclusion_list = list(body.inclusion_rules)
    exclusion_list = list(body.exclusion_rules)

    for case in snapshot.cases:
        reasons: List[str] = []
        if str(case.get("index_event_concept_id")) != index_concept:
            reasons.append("index_event_not_approved")
        for field in body.required_data_completeness:
            if case.get(field) is None:
                missing_counts[field] = missing_counts.get(field, 0) + 1
                reasons.append(f"missing_{field}")
        ok_incl, incl_reasons = eval_rules(inclusion_list, case)
        if not ok_incl:
            reasons.extend(incl_reasons)
        ok_excl, excl_hits = eval_rules(exclusion_list, case)
        if not ok_excl:
            reasons.append("exclusion_triggered")
            reasons.extend(excl_hits)
        root = query.get("root")
        if isinstance(root, dict) and not eval_expr(root, case):
            reasons.append("declarative_query_failed")
        if temporal_cutoff_days is not None:
            tw = body.time_window
            if tw.end_offset_days > temporal_cutoff_days:
                reasons.append("temporal_cutoff_exceeded")

        if reasons:
            classifications.append(
                CaseClassification(synthetic_case_id=str(case["synthetic_case_id"]), eligibility="ineligible", reasons=tuple(reasons))
            )
            continue

        if not case.get("follow_up_complete"):
            incomplete_follow_up += 1
            classifications.append(
                CaseClassification(
                    synthetic_case_id=str(case["synthetic_case_id"]),
                    eligibility="eligible_incomplete_follow_up",
                    reasons=("follow_up_incomplete",),
                )
            )
            eligible_cases.append(case)
            continue

        classifications.append(
            CaseClassification(synthetic_case_id=str(case["synthetic_case_id"]), eligibility="eligible", reasons=())
        )
        eligible_cases.append(case)

    denominator = len(eligible_cases)
    outcome_obs = sum(1 for c in eligible_cases if c.get("outcome_observed"))
    hba1c_vals = [float(c["hba1c_baseline"]) for c in eligible_cases if c.get("hba1c_baseline") is not None]
    mean_hba1c = sum(hba1c_vals) / len(hba1c_vals) if hba1c_vals else None

    aggregates: Dict[str, Any] = {
        "count_eligible": denominator,
        "count_outcome_observed": outcome_obs,
        "mean_hba1c_baseline": round(mean_hba1c, 4) if mean_hba1c is not None else None,
    }
    aggregates, suppressed = apply_suppression(aggregates, denominator=denominator, threshold=pol.suppression_threshold)

    coverage = {
        "cases_examined": len(snapshot.cases),
        "eligible": denominator,
        "ineligible": len([c for c in classifications if c.eligibility == "ineligible"]),
    }

    return CohortRunResult(
        aggregates=aggregates,
        denominator_eligible=denominator,
        incomplete_follow_up_count=incomplete_follow_up,
        suppressed_fields=suppressed,
        coverage=coverage,
        missing_data_summary=missing_counts,
        case_classifications=tuple(classifications),
    )


def fingerprint_site_run(site_id: str, body: CohortDefinitionBody) -> Dict[str, str]:
    snap = get_synthetic_site(site_id)
    return {
        "query_digest": compile_query_digest(body.declarative_query),
        "checkpoint": snap.data_checkpoint_id,
        "profile": snap.data_profile_version,
        "compiler": "medx_cohort_local_v1",
    }