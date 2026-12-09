"""Small-group and repeated-query release policy — fail closed toward suppression."""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml

from src.medical.federated_research.constants import DEFAULT_K_MIN, DEFAULT_MAX_EQUIVALENT_QUERIES_PER_RUN
from src.medical.federated_research.models import SiteRunStatus

CoverageMetadataDict = Dict[str, Any]


@dataclass(frozen=True)
class FederatedReleasePolicy:
    policy_version: str
    k_anonymity_min_cell: int
    max_equivalent_queries_per_run: int
    suppress_diagnostic_on_release: bool
    limits_note: str

    def query_fingerprint(self, *, template_id: str, dimensions: Dict[str, str]) -> str:
        canonical = json.dumps({"template_id": template_id, "dimensions": dimensions}, sort_keys=True)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:32]


def load_release_policy(path: Optional[Path] = None) -> FederatedReleasePolicy:
    cfg = path or Path(
        (os.environ.get("S3M_MEDX_FEDERATED_RELEASE_POLICY") or "configs/medical/federated_research_release_policy_v1.yaml").strip()
    )
    if not cfg.is_file():
        return FederatedReleasePolicy(
            policy_version="medx.federated_release.v1",
            k_anonymity_min_cell=DEFAULT_K_MIN,
            max_equivalent_queries_per_run=DEFAULT_MAX_EQUIVALENT_QUERIES_PER_RUN,
            suppress_diagnostic_on_release=True,
            limits_note="inline default policy",
        )
    raw = yaml.safe_load(cfg.read_text(encoding="utf-8")) or {}
    return FederatedReleasePolicy(
        policy_version=str(raw.get("policy_version") or "medx.federated_release.v1"),
        k_anonymity_min_cell=int(raw.get("k_anonymity_min_cell") or DEFAULT_K_MIN),
        max_equivalent_queries_per_run=int(raw.get("max_equivalent_queries_per_run") or DEFAULT_MAX_EQUIVALENT_QUERIES_PER_RUN),
        suppress_diagnostic_on_release=bool(raw.get("suppress_diagnostic_on_release", True)),
        limits_note=str(raw.get("limits_note") or ""),
    )


def apply_release_policy_to_counts(
    *,
    policy: FederatedReleasePolicy,
    eligible: int,
    observed: int,
    mean_days: Optional[float],
    permitted_keys: Tuple[str, ...],
) -> Tuple[SiteRunStatus, Dict[str, Any], CoverageMetadataDict]:
    """Suppress cell counts when k-threshold not met; never emit partial numerators alone."""
    coverage: CoverageMetadataDict = {
        "denominator_comparable": True,
    }
    if eligible < policy.k_anonymity_min_cell:
        coverage["coverage_note"] = (
            f"eligible cohort size below k={policy.k_anonymity_min_cell}; counts withheld"
        )
        return SiteRunStatus.SUPPRESSED, {}, coverage

    aggregates: Dict[str, Any] = {}
    if "eligible_count" in permitted_keys:
        aggregates["eligible_count"] = eligible
    if "observed_outcome_count" in permitted_keys:
        aggregates["observed_outcome_count"] = observed
    if "mean_days_to_followup" in permitted_keys and mean_days is not None:
        aggregates["mean_days_to_followup"] = round(mean_days, 3)

    coverage["eligible_patients"] = eligible
    coverage["observed_outcomes"] = observed
    return SiteRunStatus.COMPLETED, aggregates, coverage


def coordinator_combined_totals_allowed(
    *,
    site_statuses: List[SiteRunStatus],
    combination_groups: List[str],
    outcome_versions: List[str],
    denominators_comparable: List[bool],
) -> Tuple[bool, Optional[str]]:
    if len(set(combination_groups)) != 1:
        return False, "distinct combination_group values — leave site results separate"
    if len(set(outcome_versions)) != 1:
        return False, "outcome_definition_version mismatch — incomparable denominators"
    if not all(denominators_comparable):
        return False, "site marked denominator incomparable — do not pool"
    if any(s != SiteRunStatus.COMPLETED for s in site_statuses):
        return False, "not all sites completed — pooling would reveal suppressed or partial cells"
    return True, None