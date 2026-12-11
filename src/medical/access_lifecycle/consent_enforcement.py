"""Patient consent decisions — deny by default; log every permit for the access dashboard."""

from __future__ import annotations

from datetime import datetime, timezone
from functools import lru_cache
from typing import Optional

from src.medical.access_lifecycle.consent_models import (
    ConsentDataCategory,
    ConsentDecision,
    ConsentOutcome,
    ConsentPurpose,
    normalize_consent_category,
    normalize_consent_purpose,
)
from src.medical.access_lifecycle.consent_repository import (
    MedxConsentGrantRepository,
    new_log_entry,
)
from src.medical.workflow.principal import MedxWorkflowPrincipal


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def decide(
    principal: MedxWorkflowPrincipal,
    patient_ref: str,
    category: str,
    purpose: str,
    *,
    repo: Optional[MedxConsentGrantRepository] = None,
    record_access_log: bool = True,
) -> ConsentDecision:
    """Return permit only when an active patient grant covers recipient, category, purpose, and time."""
    store = repo or MedxConsentGrantRepository()
    norm_cat = normalize_consent_category(category)
    norm_purpose = normalize_consent_purpose(purpose)
    now = _utc_now()
    patient = (patient_ref or "").strip()
    actor = (principal.actor_id or "").strip()

    if not patient or not actor:
        return ConsentDecision(
            ConsentOutcome.DENY,
            "missing_patient_or_principal",
            normalized_category=norm_cat,
            normalized_purpose=norm_purpose,
        )

    grants = store.list_active_grants_for_accessor(patient_ref=patient, accessor_actor_id=actor)
    if not grants:
        return ConsentDecision(
            ConsentOutcome.DENY,
            "no_consent_grant",
            normalized_category=norm_cat,
            normalized_purpose=norm_purpose,
        )

    # 42 CFR Part 2 — SUD categories require explicit patient grant including sud_part2.
    if norm_cat == ConsentDataCategory.SUD_PART2.value:
        sud_ok = any(
            g.is_effective_at(now)
            and ConsentDataCategory.SUD_PART2.value in g.categories
            and norm_purpose in g.purposes
            for g in grants
        )
        if not sud_ok:
            return ConsentDecision(
                ConsentOutcome.DENY,
                "sud_part2_consent_required",
                normalized_category=norm_cat,
                normalized_purpose=norm_purpose,
            )

    matched_id: Optional[str] = None
    for grant in grants:
        if not grant.is_effective_at(now):
            continue
        if norm_cat and norm_cat not in grant.categories:
            continue
        if norm_purpose not in grant.purposes:
            continue
        matched_id = grant.grant_id
        break

    if matched_id is None:
        if norm_purpose == ConsentPurpose.RESEARCH.value:
            return ConsentDecision(
                ConsentOutcome.DENY,
                "research_purpose_not_covered",
                normalized_category=norm_cat,
                normalized_purpose=norm_purpose,
            )
        return ConsentDecision(
            ConsentOutcome.DENY,
            "category_or_purpose_not_granted",
            normalized_category=norm_cat,
            normalized_purpose=norm_purpose,
        )

    if record_access_log:
        store.append_access_log(
            new_log_entry(
                patient_ref=patient,
                accessor_actor_id=actor,
                category=norm_cat,
                purpose=norm_purpose,
                grant_id=matched_id,
                occurred_at=now,
            )
        )

    return ConsentDecision(
        ConsentOutcome.PERMIT,
        "active_consent_grant",
        grant_id=matched_id,
        normalized_category=norm_cat,
        normalized_purpose=norm_purpose,
    )


def reset_consent_enforcement_cache() -> None:
    get_consent_enforcement_repo.cache_clear()


@lru_cache(maxsize=1)
def get_consent_enforcement_repo() -> MedxConsentGrantRepository:
    return MedxConsentGrantRepository()
