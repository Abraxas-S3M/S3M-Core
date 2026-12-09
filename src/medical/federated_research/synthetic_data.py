"""Seed synthetic per-site cohort datasets — labeled SYNTHETIC only."""

from __future__ import annotations

from typing import Any, Dict, List

from src.medical.federated_research.constants import (
    COHORT_IMAGING_FOLLOWUP_V1,
    COHORT_IMAGING_FOLLOWUP_V1_REVISION,
    OUTCOME_FOLLOWUP_CT_V1,
    OUTCOME_FOLLOWUP_CT_V2_INCOMPATIBLE,
    QUERY_TEMPLATE_FOLLOWUP_RATE,
    SITE_ALPHA,
    SITE_BRAVO,
)
from src.medical.federated_research.site_store import FederatedSiteStore, SiteGrant


def _member(token: str, *, observed: bool, days: float | None, not_yet_due: int = 0, incomplete: int = 0) -> Dict[str, Any]:
    return {
        "patient_token": token,
        "index_nodule_imaging": 1,
        "followup_window_open": 1,
        "outcome_observed": 1 if observed else 0,
        "days_to_followup": days,
        "not_yet_due": not_yet_due,
        "follow_up_incomplete": incomplete,
    }


def seed_site_alpha(store: FederatedSiteStore) -> None:
    """12 eligible members — above k=5; 8 observed outcomes."""
    rows: List[Dict[str, Any]] = []
    for idx in range(12):
        observed = idx < 8
        rows.append(_member(f"SYNTHETIC-ALPHA-P{idx:03d}", observed=observed, days=42.0 + idx if observed else None))
    store.replace_synthetic_members(rows)
    store.upsert_grant(
        SiteGrant(
            grant_id="grant-alpha-imaging-v1",
            site_id=SITE_ALPHA,
            tenant_id="tenant-synthetic-alpha",
            actor_id="research-coordinator",
            cohort_id=COHORT_IMAGING_FOLLOWUP_V1,
            cohort_revision=COHORT_IMAGING_FOLLOWUP_V1_REVISION,
            template_ids=[QUERY_TEMPLATE_FOLLOWUP_RATE],
            outcome_definition_version=OUTCOME_FOLLOWUP_CT_V1,
            active=True,
        )
    )
    store.set_config("site", {"site_id": SITE_ALPHA, "data_checkpoint": "alpha-cp-2026-01", "available": True})


def seed_site_bravo(store: FederatedSiteStore, *, variant: str = "full") -> None:
    """
    variant=full: 11 eligible (combinable with alpha).
    variant=small: 4 eligible (suppressed).
    variant=unavailable: site flag unavailable.
    variant=partial: executor returns incomplete mid-run.
    variant=incompatible: outcome definition v2.
    """
    if variant == "small":
        rows = [_member(f"SYNTHETIC-BRAVO-P{idx:03d}", observed=idx < 2, days=30.0 + idx) for idx in range(4)]
        checkpoint = "bravo-cp-small-2026-01"
    elif variant == "full":
        rows = [_member(f"SYNTHETIC-BRAVO-P{idx:03d}", observed=idx < 7, days=35.0 + idx) for idx in range(11)]
        checkpoint = "bravo-cp-2026-01"
    else:
        rows = [_member(f"SYNTHETIC-BRAVO-P{idx:03d}", observed=idx < 7, days=35.0 + idx) for idx in range(11)]
        checkpoint = "bravo-cp-2026-01"

    store.replace_synthetic_members(rows)
    outcome = OUTCOME_FOLLOWUP_CT_V2_INCOMPATIBLE if variant == "incompatible" else OUTCOME_FOLLOWUP_CT_V1
    store.upsert_grant(
        SiteGrant(
            grant_id="grant-bravo-imaging-v1",
            site_id=SITE_BRAVO,
            tenant_id="tenant-synthetic-bravo",
            actor_id="research-coordinator",
            cohort_id=COHORT_IMAGING_FOLLOWUP_V1,
            cohort_revision=COHORT_IMAGING_FOLLOWUP_V1_REVISION,
            template_ids=[QUERY_TEMPLATE_FOLLOWUP_RATE],
            outcome_definition_version=outcome,
            active=variant != "auth_denied",
        )
    )
    store.set_config(
        "site",
        {
            "site_id": SITE_BRAVO,
            "data_checkpoint": checkpoint,
            "available": variant != "unavailable",
            "force_partial": variant == "partial",
            "variant": variant,
        },
    )