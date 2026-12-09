"""Deterministic pairwise claim comparison — preserves producer wording and source dependencies."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set

from src.medical.handoff.arbitration_policy import (
    ARBITRATION_POLICY_VERSION,
    compare_follow_up_intervals,
    compare_interpretation_text,
    compare_measurement_quantities,
)
from src.medical.handoff.claim_types import (
    ClaimRelationship,
    MedxStructuredClaimType,
    StructuredClaim,
)


def stable_comparison_id(
    *,
    batch_id: str,
    subject: str,
    claim_type: str,
    claim_a_id: str,
    claim_b_id: str,
    checkpoint: str,
) -> str:
    a, b = sorted((claim_a_id, claim_b_id))
    digest = hashlib.sha256(
        f"{batch_id}|{subject}|{claim_type}|{a}|{b}|{checkpoint}|{ARBITRATION_POLICY_VERSION}".encode()
    ).hexdigest()[:24]
    return f"arb-cmp-{digest}"


@dataclass
class ArbitrationCandidate:
    comparison_id: str
    batch_id: str
    subject: str
    claim_type: str
    disputed_statement: str
    relationship: ClaimRelationship
    grouping_reason: str
    producer_assertions: List[Dict[str, Any]] = field(default_factory=list)
    evidence_used: List[Dict[str, Any]] = field(default_factory=list)
    shared_source_dependency: bool = False
    quantity_detail: Optional[Dict[str, Any]] = None
    missing_evidence_codes: List[str] = field(default_factory=list)
    producer_versions: Dict[str, str] = field(default_factory=dict)
    comparator_policy: str = ARBITRATION_POLICY_VERSION
    checkpoint: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "comparison_id": self.comparison_id,
            "batch_id": self.batch_id,
            "subject": self.subject,
            "claim_type": self.claim_type,
            "disputed_statement": self.disputed_statement,
            "relationship": self.relationship.value,
            "grouping_reason": self.grouping_reason,
            "producer_assertions": self.producer_assertions,
            "evidence_used": self.evidence_used,
            "shared_source_dependency": self.shared_source_dependency,
            "quantity_detail": self.quantity_detail,
            "missing_evidence_codes": self.missing_evidence_codes,
            "producer_versions": self.producer_versions,
            "comparator_policy": self.comparator_policy,
            "checkpoint": self.checkpoint,
            "clinical_truth_selected": False,
        }


def _assertion_block(claim: StructuredClaim) -> Dict[str, Any]:
    return {
        "producer_id": claim.producer_id,
        "claim_id": claim.claim_id,
        "assertion_text": claim.assertion_text,
        "assumptions": list(claim.assumptions),
        "citations": list(claim.citations),
        "confidence": claim.confidence,
        "abstained": claim.abstained,
        "abstention_reason": claim.abstention_reason,
    }


def _evidence_block(claim: StructuredClaim) -> Dict[str, Any]:
    return {
        "claim_id": claim.claim_id,
        "source_revision_key": claim.locator.source_revision_key,
        "source_id": claim.locator.source_id,
        "locator": claim.locator.to_dict(),
        "observed_value": claim.observed_value,
        "interpretation": claim.interpretation,
        "time_window": claim.time_window,
        "method": claim.method,
    }


def compare_claim_pair(
    left: StructuredClaim,
    right: StructuredClaim,
    *,
    batch_id: str,
    checkpoint: str,
    snapshot_revision_keys: Set[str],
    task_required_subjects: Set[str],
) -> ArbitrationCandidate:
    """Classify relationship between two claims on the same subject and type."""
    comparison_id = stable_comparison_id(
        batch_id=batch_id,
        subject=left.subject,
        claim_type=left.claim_type.value,
        claim_a_id=left.claim_id,
        claim_b_id=right.claim_id,
        checkpoint=checkpoint,
    )
    disputed = f"{left.subject} ({left.claim_type.value})"
    versions = {left.producer_id: left.producer_version, right.producer_id: right.producer_version}

    if left.abstained or right.abstained:
        return ArbitrationCandidate(
            comparison_id=comparison_id,
            batch_id=batch_id,
            subject=left.subject,
            claim_type=left.claim_type.value,
            disputed_statement=disputed,
            relationship=ClaimRelationship.PRODUCER_ABSTENTION,
            grouping_reason="one_or_both_producers_abstained",
            producer_assertions=[_assertion_block(left), _assertion_block(right)],
            evidence_used=[_evidence_block(left), _evidence_block(right)],
            producer_versions=versions,
            checkpoint=checkpoint,
        )

    missing: List[str] = []
    for claim in (left, right):
        if claim.locator.source_revision_key not in snapshot_revision_keys:
            missing.append(f"snapshot_missing:{claim.locator.source_revision_key}")
    if left.subject in task_required_subjects:
        for claim in (left, right):
            if not claim.locator.source_revision_key:
                missing.append(f"required_source_unpinned:{claim.claim_id}")
    if missing:
        return ArbitrationCandidate(
            comparison_id=comparison_id,
            batch_id=batch_id,
            subject=left.subject,
            claim_type=left.claim_type.value,
            disputed_statement=disputed,
            relationship=ClaimRelationship.MISSING_EVIDENCE,
            grouping_reason="snapshot_or_task_coverage_gap",
            producer_assertions=[_assertion_block(left), _assertion_block(right)],
            evidence_used=[_evidence_block(left), _evidence_block(right)],
            missing_evidence_codes=missing,
            producer_versions=versions,
            checkpoint=checkpoint,
        )

    same_source = left.underlying_source_key() == right.underlying_source_key()
    if same_source:
        rel = ClaimRelationship.SHARED_SOURCE
        reason = "both_cite_same_underlying_source_revision_not_independent_corroboration"
    else:
        rel = None  # type: ignore[assignment]
        reason = ""

    quantity_detail: Optional[Dict[str, Any]] = None
    if left.claim_type == MedxStructuredClaimType.MEASUREMENT_QUANTITY:
        qres, quantity_detail = compare_measurement_quantities(
            left.observed_value, right.observed_value, subject=left.subject
        )
        if qres == "incompatible_units":
            rel = ClaimRelationship.INCOMPARABLE
            reason = "quantity_units_not_reconcilable_under_policy"
        elif qres == "contradiction_preserved":
            rel = ClaimRelationship.SUBSTANTIVE_DISAGREEMENT
            reason = "reconciled_quantities_disagree_both_values_preserved"
        elif qres in {"comparable_equal", "comparable_converted"}:
            if same_source:
                rel = ClaimRelationship.SHARED_SOURCE
                reason = "same_source_with_matching_quantity_not_independent_corroboration"
            else:
                rel = ClaimRelationship.AGREEMENT
                reason = "independent_sources_reconciled_to_same_quantity"
        else:
            rel = ClaimRelationship.INCOMPARABLE
            reason = f"quantity_comparison_withheld:{qres}"

    elif left.claim_type == MedxStructuredClaimType.FOLLOW_UP_INTERVAL:
        qres, quantity_detail = compare_follow_up_intervals(left.observed_value, right.observed_value)
        if qres == "incompatible_units":
            rel = ClaimRelationship.INCOMPARABLE
            reason = "follow_up_interval_units_not_comparable"
        elif qres == "contradiction_preserved":
            rel = ClaimRelationship.SUBSTANTIVE_DISAGREEMENT
            reason = "follow_up_intervals_disagree"
        elif qres == "comparable_equal":
            rel = ClaimRelationship.SHARED_SOURCE if same_source else ClaimRelationship.AGREEMENT
            reason = (
                "same_source_matching_interval"
                if same_source
                else "independent_sources_agree_on_interval"
            )
        else:
            rel = ClaimRelationship.INCOMPARABLE
            reason = f"interval_comparison_withheld:{qres}"

    elif left.claim_type == MedxStructuredClaimType.TEMPORAL_OBSERVATION:
        l_tw, r_tw = left.time_window or {}, right.time_window or {}
        if l_tw.get("effective") != r_tw.get("effective"):
            rel = ClaimRelationship.SUBSTANTIVE_DISAGREEMENT
            reason = "observation_effective_time_differs"
        elif same_source:
            rel = ClaimRelationship.SHARED_SOURCE
            reason = "temporal_observation_same_source"
        else:
            t_res, quantity_detail = compare_interpretation_text(
                left.assertion_text, right.assertion_text
            )
            rel = (
                ClaimRelationship.AGREEMENT
                if t_res == "comparable_equal"
                else ClaimRelationship.SUBSTANTIVE_DISAGREEMENT
            )
            reason = "temporal_observation_text_compare"

    else:
        t_res, quantity_detail = compare_interpretation_text(left.assertion_text, right.assertion_text)
        if t_res == "comparable_equal":
            rel = ClaimRelationship.SHARED_SOURCE if same_source else ClaimRelationship.AGREEMENT
            reason = "interpretation_text_match" if not same_source else "same_source_text_match"
        else:
            rel = ClaimRelationship.SUBSTANTIVE_DISAGREEMENT
            reason = "interpretation_text_differs"

    assert rel is not None
    return ArbitrationCandidate(
        comparison_id=comparison_id,
        batch_id=batch_id,
        subject=left.subject,
        claim_type=left.claim_type.value,
        disputed_statement=disputed,
        relationship=rel,
        grouping_reason=reason,
        producer_assertions=[_assertion_block(left), _assertion_block(right)],
        evidence_used=[_evidence_block(left), _evidence_block(right)],
        shared_source_dependency=same_source,
        quantity_detail=quantity_detail,
        producer_versions=versions,
        checkpoint=checkpoint,
    )


def arbitrate_batch(
    *,
    batch_id: str,
    claims: List[StructuredClaim],
    checkpoint: str,
    snapshot_revision_keys: Set[str],
    task_required_subjects: Optional[Set[str]] = None,
) -> List[ArbitrationCandidate]:
    """Group claims by type+subject and emit pairwise candidates (deterministic order)."""
    required = task_required_subjects or set()
    by_group: Dict[str, List[StructuredClaim]] = {}
    for claim in claims:
        by_group.setdefault(claim.grouping_key(), []).append(claim)

    candidates: List[ArbitrationCandidate] = []
    for key in sorted(by_group.keys()):
        group = sorted(by_group[key], key=lambda c: (c.producer_id, c.claim_id))
        if len(group) < 2:
            continue
        for i in range(len(group)):
            for j in range(i + 1, len(group)):
                candidates.append(
                    compare_claim_pair(
                        group[i],
                        group[j],
                        batch_id=batch_id,
                        checkpoint=checkpoint,
                        snapshot_revision_keys=snapshot_revision_keys,
                        task_required_subjects=required,
                    )
                )
    return candidates