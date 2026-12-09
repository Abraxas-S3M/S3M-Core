"""Decide when site-level aggregates may be pooled — preserve incomparable denominators."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from src.medical.federated_research.constants import COMBINATION_RULES_VERSION
from src.medical.federated_research.models import SiteRunStatus
from src.medical.federated_research.release_policy import coordinator_combined_totals_allowed


def build_coordinator_summary(site_envelopes: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Produce coordinator-facing summary without re-identifying suppressed cells."""
    statuses = [SiteRunStatus(str(e.get("status"))) for e in site_envelopes]
    groups = [str((e.get("compatibility") or {}).get("combination_group") or "") for e in site_envelopes]
    outcomes = [str(e.get("outcome_definition_version") or "") for e in site_envelopes]
    comparable = [bool((e.get("coverage") or {}).get("denominator_comparable", True)) for e in site_envelopes]

    may_combine, reason = coordinator_combined_totals_allowed(
        site_statuses=statuses,
        combination_groups=groups,
        outcome_versions=outcomes,
        denominators_comparable=comparable,
    )

    combined: Optional[Dict[str, Any]] = None
    if may_combine:
        eligible = sum(int(e.get("aggregates", {}).get("eligible_count") or 0) for e in site_envelopes)
        observed = sum(int(e.get("aggregates", {}).get("observed_outcome_count") or 0) for e in site_envelopes)
        weighted_days_num = 0.0
        weighted_days_den = 0
        for e in site_envelopes:
            agg = e.get("aggregates") or {}
            ec = int(agg.get("eligible_count") or 0)
            md = agg.get("mean_days_to_followup")
            if md is not None and ec:
                weighted_days_num += float(md) * ec
                weighted_days_den += ec
        combined = {
            "eligible_count": eligible,
            "observed_outcome_count": observed,
            "mean_days_to_followup": round(weighted_days_num / weighted_days_den, 3) if weighted_days_den else None,
        }

    return {
        "combination_rules_version": COMBINATION_RULES_VERSION,
        "sites": [
            {
                "site_id": e.get("site_id"),
                "status": e.get("status"),
                "outcome_definition_version": e.get("outcome_definition_version"),
                "data_checkpoint": e.get("data_checkpoint"),
                "coverage": e.get("coverage"),
                "aggregates": e.get("aggregates"),
            }
            for e in site_envelopes
        ],
        "combined_aggregates": combined,
        "combined_permitted": may_combine,
        "combined_withheld_reason": reason,
    }