"""Reference review and adjudication workflow for silent pilot cases."""

from __future__ import annotations

from typing import List, Optional, Sequence, Tuple

from src.medical.silent_pilot.models import (
    AdjudicationRecord,
    FollowUpExpectation,
    ReviewerAssessment,
    SealedReferenceDecision,
    reference_from_reviewers,
)


def reviewers_disagree(assessments: Sequence[ReviewerAssessment]) -> bool:
    expectations = {a.follow_up_expected for a in assessments if a.follow_up_expected != FollowUpExpectation.UNRESOLVED}
    return len(expectations) > 1


def build_reference_decision(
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
    """Seal reference after unanimous review or explicit adjudication."""
    if reviewers_disagree(assessments) and adjudication is None:
        raise ValueError("adjudication required when reviewers disagree on follow-up expectation")
    return reference_from_reviewers(
        case_id=case_id,
        checkpoint_id=checkpoint_id,
        sealed_at=sealed_at,
        assessments=list(assessments),
        adjudication=adjudication,
        revision=revision,
        supersedes_revision=supersedes_revision,
        correction_reason=correction_reason,
    )


def correct_reference_decision(
    prior: SealedReferenceDecision,
    *,
    case_id: str,
    checkpoint_id: str,
    sealed_at: str,
    assessments: Sequence[ReviewerAssessment],
    adjudication: AdjudicationRecord,
    correction_reason: str,
) -> SealedReferenceDecision:
    """Record a correction as a new revision without mutating the prior seal."""
    return build_reference_decision(
        case_id=case_id,
        checkpoint_id=checkpoint_id,
        sealed_at=sealed_at,
        assessments=assessments,
        adjudication=adjudication,
        revision=prior.revision + 1,
        supersedes_revision=prior.revision,
        correction_reason=correction_reason,
    )


def adjudication_from_conflict(
    *,
    adjudicator_id: str,
    assessments: Sequence[ReviewerAssessment],
    deciding: FollowUpExpectation,
    rationale: str,
) -> Tuple[AdjudicationRecord, List[str]]:
    ids = [a.reviewer_id for a in assessments]
    return (
        AdjudicationRecord(
            adjudicator_id=adjudicator_id,
            deciding_follow_up_expected=deciding,
            rationale=rationale,
            disagreements_resolved=ids,
        ),
        ids,
    )