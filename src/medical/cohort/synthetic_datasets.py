"""Two synthetic local site datasets — deliberate mapping and follow-up divergence for comparability tests."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List

from src.medical.cohort.constants import SYNTHETIC_PROFILE_SITE_ALPHA, SYNTHETIC_PROFILE_SITE_BETA

# Canonical study index concept (approved in cohort definition).
CANONICAL_T2D_INDEX_CONCEPT = "OMOP:201826"

# Site beta maps the same clinical event to a legacy local code — must be flagged before pooling.
SITE_BETA_LEGACY_INDEX_CONCEPT = "LOCAL:DM2_ONSET_LEGACY"


@dataclass(frozen=True)
class SyntheticSiteSnapshot:
    site_id: str
    data_profile_version: str
    data_checkpoint_id: str
    event_mapping_note: str
    cases: tuple[Dict[str, Any], ...]


def site_alpha_snapshot() -> SyntheticSiteSnapshot:
    """Higher follow-up completeness; canonical OMOP index mapping."""
    return SyntheticSiteSnapshot(
        site_id="site-alpha",
        data_profile_version=SYNTHETIC_PROFILE_SITE_ALPHA,
        data_checkpoint_id="ckpt-alpha-2026-06-01",
        event_mapping_note="canonical_omop_index",
        cases=(
            {
                "synthetic_case_id": "syn-a-001",
                "age_years": 54,
                "index_event_concept_id": CANONICAL_T2D_INDEX_CONCEPT,
                "hba1c_baseline": 7.2,
                "on_metformin": True,
                "outcome_observed": True,
                "follow_up_complete": True,
            },
            {
                "synthetic_case_id": "syn-a-002",
                "age_years": 61,
                "index_event_concept_id": CANONICAL_T2D_INDEX_CONCEPT,
                "hba1c_baseline": 8.1,
                "on_metformin": True,
                "outcome_observed": False,
                "follow_up_complete": True,
            },
            {
                "synthetic_case_id": "syn-a-003",
                "age_years": 48,
                "index_event_concept_id": CANONICAL_T2D_INDEX_CONCEPT,
                "hba1c_baseline": 6.9,
                "on_metformin": False,
                "outcome_observed": True,
                "follow_up_complete": True,
            },
            {
                "synthetic_case_id": "syn-a-004",
                "age_years": 70,
                "index_event_concept_id": CANONICAL_T2D_INDEX_CONCEPT,
                "hba1c_baseline": 9.0,
                "on_metformin": True,
                "outcome_observed": False,
                "follow_up_complete": False,
            },
        ),
    )


def site_beta_snapshot() -> SyntheticSiteSnapshot:
    """Legacy event codes and worse follow-up completeness — not poolable without harmonization."""
    cases: List[Dict[str, Any]] = []
    for i, (age, hba1c, complete) in enumerate(
        [
            (55, 7.0, True),
            (62, 8.3, False),
            (49, 6.8, False),
            (71, 9.2, False),
        ],
        start=1,
    ):
        cases.append(
            {
                "synthetic_case_id": f"syn-b-{i:03d}",
                "age_years": age,
                "index_event_concept_id": SITE_BETA_LEGACY_INDEX_CONCEPT,
                "hba1c_baseline": hba1c,
                "on_metformin": i != 3,
                "outcome_observed": i in (1, 3),
                "follow_up_complete": complete,
            }
        )
    return SyntheticSiteSnapshot(
        site_id="site-beta",
        data_profile_version=SYNTHETIC_PROFILE_SITE_BETA,
        data_checkpoint_id="ckpt-beta-2026-06-01",
        event_mapping_note="legacy_local_index_codes",
        cases=tuple(cases),
    )


def get_synthetic_site(site_id: str) -> SyntheticSiteSnapshot:
    if site_id == "site-alpha":
        return site_alpha_snapshot()
    if site_id == "site-beta":
        return site_beta_snapshot()
    raise KeyError(site_id)


def comparability_report(alpha: SyntheticSiteSnapshot, beta: SyntheticSiteSnapshot) -> Dict[str, Any]:
    """Surface mapping and completeness deltas before cross-site comparison."""
    alpha_complete = sum(1 for c in alpha.cases if c.get("follow_up_complete"))
    beta_complete = sum(1 for c in beta.cases if c.get("follow_up_complete"))
    warnings: List[str] = []
    if alpha.event_mapping_note != beta.event_mapping_note:
        warnings.append("index_event_mapping_mismatch")
    if alpha.data_profile_version != beta.data_profile_version:
        warnings.append("data_profile_version_mismatch")
    rate_a = alpha_complete / len(alpha.cases) if alpha.cases else 0.0
    rate_b = beta_complete / len(beta.cases) if beta.cases else 0.0
    if abs(rate_a - rate_b) > 0.15:
        warnings.append("follow_up_completeness_divergence")
    return {
        "poolable": len(warnings) == 0,
        "warnings": warnings,
        "follow_up_complete_rate": {"site-alpha": rate_a, "site-beta": rate_b},
        "index_mapping": {
            "site-alpha": alpha.event_mapping_note,
            "site-beta": beta.event_mapping_note,
        },
    }