"""Domain models for silent pilot reference review and shadow comparison."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Mapping, Optional, Sequence


class FollowUpExpectation(str, Enum):
    EXPECTED = "expected"
    NOT_EXPECTED = "not_expected"
    UNRESOLVED = "unresolved"


@dataclass(frozen=True)
class EvidenceArtifact:
    artifact_id: str
    kind: str
    effective_time: str
    fields: Dict[str, str]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "artifact_id": self.artifact_id,
            "kind": self.kind,
            "effective_time": self.effective_time,
            "fields": dict(self.fields),
        }


@dataclass(frozen=True)
class FrozenCaseInput:
    """Checkpoint-frozen inputs shared by baseline and shadow evaluators."""

    case_id: str
    checkpoint_id: str
    evidence_cutoff_at: str
    patient_id: str
    artifacts: Sequence[EvidenceArtifact]
    grant_revoked: bool = False
    amendment_received_at: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "case_id": self.case_id,
            "checkpoint_id": self.checkpoint_id,
            "evidence_cutoff_at": self.evidence_cutoff_at,
            "patient_id": self.patient_id,
            "artifacts": [a.to_dict() for a in self.artifacts],
            "grant_revoked": self.grant_revoked,
            "amendment_received_at": self.amendment_received_at,
        }


@dataclass
class ReviewerAssessment:
    """Independent reviewer judgment at the case checkpoint."""

    reviewer_id: str
    visible_artifact_ids: List[str]
    follow_up_expected: FollowUpExpectation
    evidence_basis: List[str]
    ambiguity_notes: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "reviewer_id": self.reviewer_id,
            "visible_artifact_ids": list(self.visible_artifact_ids),
            "follow_up_expected": self.follow_up_expected.value,
            "evidence_basis": list(self.evidence_basis),
            "ambiguity_notes": self.ambiguity_notes,
        }


@dataclass
class AdjudicationRecord:
    adjudicator_id: str
    deciding_follow_up_expected: FollowUpExpectation
    rationale: str
    disagreements_resolved: List[str]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "adjudicator_id": self.adjudicator_id,
            "deciding_follow_up_expected": self.deciding_follow_up_expected.value,
            "rationale": self.rationale,
            "disagreements_resolved": list(self.disagreements_resolved),
        }


@dataclass
class SealedReferenceDecision:
    revision: int
    sealed_at: str
    follow_up_expected: FollowUpExpectation
    content_hash: str
    reviewer_assessments: List[ReviewerAssessment]
    adjudication: Optional[AdjudicationRecord] = None
    supersedes_revision: Optional[int] = None
    correction_reason: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "revision": self.revision,
            "sealed_at": self.sealed_at,
            "follow_up_expected": self.follow_up_expected.value,
            "content_hash": self.content_hash,
            "reviewer_assessments": [r.to_dict() for r in self.reviewer_assessments],
            "adjudication": self.adjudication.to_dict() if self.adjudication else None,
            "supersedes_revision": self.supersedes_revision,
            "correction_reason": self.correction_reason,
        }


@dataclass
class CitationClaim:
    passage_field: str
    start: int
    end: int
    claimed_fingerprint: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "passage_field": self.passage_field,
            "start": self.start,
            "end": self.end,
            "claimed_fingerprint": self.claimed_fingerprint,
        }


@dataclass
class AssistOutput:
    """Candidate assist output (baseline or shadow) for one frozen case."""

    engine_id: str
    follow_up_expected: FollowUpExpectation
    proposes_clinical_review: bool
    abstained: bool
    abstention_reason: Optional[str]
    citations: List[CitationClaim]
    amendment_timing_ok: bool
    notes: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "engine_id": self.engine_id,
            "follow_up_expected": self.follow_up_expected.value,
            "proposes_clinical_review": self.proposes_clinical_review,
            "abstained": self.abstained,
            "abstention_reason": self.abstention_reason,
            "citations": [c.to_dict() for c in self.citations],
            "amendment_timing_ok": self.amendment_timing_ok,
            "notes": list(self.notes),
        }


@dataclass
class CaseComparisonResult:
    case_id: str
    frozen_input: FrozenCaseInput
    reference: SealedReferenceDecision
    baseline: AssistOutput
    shadow: AssistOutput
    follow_up_match_baseline: bool
    follow_up_match_shadow: bool
    false_review_baseline: bool
    false_review_shadow: bool
    citation_valid_baseline: int
    citation_total_baseline: int
    citation_valid_shadow: int
    citation_total_shadow: int
    unresolved_at_checkpoint: bool

    def to_dict(self) -> Dict[str, Any]:
        return {
            "case_id": self.case_id,
            "frozen_input": self.frozen_input.to_dict(),
            "reference": self.reference.to_dict(),
            "baseline": self.baseline.to_dict(),
            "shadow": self.shadow.to_dict(),
            "follow_up_match_baseline": self.follow_up_match_baseline,
            "follow_up_match_shadow": self.follow_up_match_shadow,
            "false_review_baseline": self.false_review_baseline,
            "false_review_shadow": self.false_review_shadow,
            "citation_valid_baseline": self.citation_valid_baseline,
            "citation_total_baseline": self.citation_total_baseline,
            "citation_valid_shadow": self.citation_valid_shadow,
            "citation_total_shadow": self.citation_total_shadow,
            "unresolved_at_checkpoint": self.unresolved_at_checkpoint,
        }


def seal_content_hash(
    *,
    case_id: str,
    checkpoint_id: str,
    follow_up_expected: FollowUpExpectation,
    reviewer_assessments: Sequence[ReviewerAssessment],
    adjudication: Optional[AdjudicationRecord],
) -> str:
    """Deterministic seal for reference comparison — corrections get a new revision body."""
    body = {
        "case_id": case_id,
        "checkpoint_id": checkpoint_id,
        "follow_up_expected": follow_up_expected.value,
        "reviewers": [r.to_dict() for r in reviewer_assessments],
        "adjudication": adjudication.to_dict() if adjudication else None,
    }
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def reference_from_reviewers(
    *,
    case_id: str,
    checkpoint_id: str,
    sealed_at: str,
    assessments: Sequence[ReviewerAssessment],
    adjudication: Optional[AdjudicationRecord] = None,
    revision: int = 1,
    supersedes_revision: Optional[int] = None,
    correction_reason: Optional[str] = None,
) -> SealedReferenceDecision:
    expectations = {a.follow_up_expected for a in assessments}
    if adjudication is not None:
        decision = adjudication.deciding_follow_up_expected
    elif len(expectations) == 1:
        decision = next(iter(expectations))
    else:
        decision = FollowUpExpectation.UNRESOLVED

    content_hash = seal_content_hash(
        case_id=case_id,
        checkpoint_id=checkpoint_id,
        follow_up_expected=decision,
        reviewer_assessments=assessments,
        adjudication=adjudication,
    )
    return SealedReferenceDecision(
        revision=revision,
        sealed_at=sealed_at,
        follow_up_expected=decision,
        content_hash=content_hash,
        reviewer_assessments=list(assessments),
        adjudication=adjudication,
        supersedes_revision=supersedes_revision,
        correction_reason=correction_reason,
    )