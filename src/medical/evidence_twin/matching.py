"""Deterministic cross-feed matching rules for synthetic PET evaluation."""

from __future__ import annotations

from typing import List, Optional, Tuple

from src.medical.evidence_twin.constants import (
    MATCHING_RULE_VERSION,
    REASON_SHARED_EVENT_IDENTIFIER,
    REASON_SIMILARITY_ONLY,
)
from src.medical.evidence_twin.models import SourceResourceIdentity
from src.medical.evidence_twin.quantities import compare_quantities


def shared_event_identifier(a: SourceResourceIdentity, b: SourceResourceIdentity) -> Optional[str]:
    """Trustworthy shared id only when namespace and value match and tenants align."""
    if a.tenant_id != b.tenant_id:
        return None
    ae = (a.payload.get("event_identifier") or {}).get("value")
    be = (b.payload.get("event_identifier") or {}).get("value")
    ans = (a.payload.get("event_identifier") or {}).get("system")
    bns = (b.payload.get("event_identifier") or {}).get("system")
    if not ae or not be or ae != be:
        return None
    if ans and bns and ans != bns:
        return None
    return str(ae)


def _internal_patient(payload: dict) -> str:
    return str(payload.get("_internal_patient_id") or "")


def similarity_score(a: SourceResourceIdentity, b: SourceResourceIdentity) -> float:
    """Weak similarity for review-queue only — never auto-confirms without shared id."""
    if a.tenant_id != b.tenant_id:
        return 0.0
    if _internal_patient(a.payload) != _internal_patient(b.payload):
        return 0.0
    if a.resource_type != b.resource_type:
        return 0.0
    if a.occurred_at != b.occurred_at:
        return 0.0
    ac = a.payload.get("loinc")
    bc = b.payload.get("loinc")
    if ac and bc and ac == bc:
        return 0.55
    return 0.0


def evaluate_pair(
    left: SourceResourceIdentity,
    right: SourceResourceIdentity,
) -> Tuple[str, List[str], str]:
    """
    Returns (disposition, reason_codes, explanation).
    disposition: no_match | auto_confirmed_candidate | review_required
    """
    if left.scoped_key == right.scoped_key:
        return "no_match", [], "same source resource"

    if left.tenant_id != right.tenant_id:
        return "no_match", [], "tenant boundary prevents cross-tenant relationship"

    shared = shared_event_identifier(left, right)
    if shared:
        field = "hba1c" if left.payload.get("loinc") == "4548-4" else "creatinine"
        qres, _ = compare_quantities(left.payload, right.payload, clinical_field=field)
        codes = [REASON_SHARED_EVENT_IDENTIFIER]
        expl = (
            f"Shared event identifier '{shared}' under matching rule {MATCHING_RULE_VERSION}. "
            f"Quantity state: {qres}."
        )
        if qres == "unresolved_contradiction_preserved":
            return "review_required", codes + ["contradictory_values"], expl
        if qres not in {"comparable", "converted"}:
            return "review_required", codes + [f"quantity_{qres}"], expl
        return "auto_confirmed_candidate", codes, expl

    sim = similarity_score(left, right)
    if sim >= 0.5:
        return (
            "review_required",
            [REASON_SIMILARITY_ONLY],
            (
                f"Clinical similarity without shared event identifier (score={sim:.2f}); "
                f"human review required under {MATCHING_RULE_VERSION}."
            ),
        )
    return "no_match", [], "insufficient identity and similarity evidence"