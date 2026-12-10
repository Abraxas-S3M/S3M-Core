"""Synthetic imaging follow-up cases for silent pilot adjudication exercises."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Mapping, Optional, Sequence

from src.medical.silent_pilot.adjudication import (
    adjudication_from_conflict,
    build_reference_decision,
    correct_reference_decision,
)
from src.medical.silent_pilot.models import (
    AdjudicationRecord,
    EvidenceArtifact,
    FollowUpExpectation,
    FrozenCaseInput,
    ReviewerAssessment,
    SealedReferenceDecision,
)
from src.medical.silent_pilot.shadow_evaluator import build_citation_fingerprint as cite_fp

_ORIGINAL_REC = "Recommend CT follow-up in 6 months for 8 mm pulmonary nodule (RUL)."
_AMENDED_REC = "Recommend CT follow-up in 3 months for 8 mm pulmonary nodule (RUL)."
_NO_FU = "No acute cardiopulmonary abnormality. Clinician correlation required."


@dataclass(frozen=True)
class SilentPilotEvalCase:
    case_id: str
    frozen: FrozenCaseInput
    reference: SealedReferenceDecision
    shadow_spec: Dict[str, Any]
    scenario_tags: Sequence[str]


def _artifact(artifact_id: str, kind: str, effective_time: str, **fields: str) -> EvidenceArtifact:
    return EvidenceArtifact(
        artifact_id=artifact_id,
        kind=kind,
        effective_time=effective_time,
        fields=dict(fields),
    )


def _case_agree_followup() -> SilentPilotEvalCase:
    frozen = FrozenCaseInput(
        case_id="syn-imaging-agree-followup",
        checkpoint_id="cp-agree-001",
        evidence_cutoff_at="2026-03-01T12:00:00Z",
        patient_id="patient-syn-001",
        artifacts=[
            _artifact(
                "rad-orig",
                "imaging_report",
                "2026-03-01T10:00:00Z",
                conclusion="SYNTHETIC CHEST CT",
                recommendation=_ORIGINAL_REC,
            ),
        ],
    )
    assessments = [
        ReviewerAssessment(
            reviewer_id="ref-rad-a",
            visible_artifact_ids=["rad-orig"],
            follow_up_expected=FollowUpExpectation.EXPECTED,
            evidence_basis=["recommendation mentions CT follow-up"],
        ),
        ReviewerAssessment(
            reviewer_id="ref-rad-b",
            visible_artifact_ids=["rad-orig"],
            follow_up_expected=FollowUpExpectation.EXPECTED,
            evidence_basis=["6-month interval stated"],
        ),
    ]
    reference = build_reference_decision(
        case_id=frozen.case_id,
        checkpoint_id=frozen.checkpoint_id,
        sealed_at="2026-03-01T12:05:00Z",
        assessments=assessments,
    )
    fields = frozen.artifacts[0].fields
    start = _ORIGINAL_REC.index("follow-up")
    end = start + len("follow-up")
    shadow_spec = {
        "follow_up_expected": "expected",
        "proposes_clinical_review": True,
        "citations": [
            {
                "passage_field": "recommendation",
                "start": start,
                "end": end,
                "claimed_fingerprint": cite_fp(fields, field="recommendation", start=start, end=end),
            }
        ],
    }
    return SilentPilotEvalCase(
        case_id=frozen.case_id,
        frozen=frozen,
        reference=reference,
        shadow_spec=shadow_spec,
        scenario_tags=("baseline", "unanimous_reference"),
    )


def _case_conflicting_reviewers() -> SilentPilotEvalCase:
    frozen = FrozenCaseInput(
        case_id="syn-imaging-conflicting-reviewers",
        checkpoint_id="cp-conflict-001",
        evidence_cutoff_at="2026-03-02T12:00:00Z",
        patient_id="patient-syn-002",
        artifacts=[
            _artifact(
                "rad-ambig",
                "imaging_report",
                "2026-03-02T09:00:00Z",
                conclusion="Tiny 3 mm nodule; optional surveillance language.",
                recommendation="Consider follow-up per local policy.",
            ),
        ],
    )
    assessments = [
        ReviewerAssessment(
            reviewer_id="ref-rad-a",
            visible_artifact_ids=["rad-ambig"],
            follow_up_expected=FollowUpExpectation.EXPECTED,
            evidence_basis=["consider follow-up phrase"],
        ),
        ReviewerAssessment(
            reviewer_id="ref-rad-b",
            visible_artifact_ids=["rad-ambig"],
            follow_up_expected=FollowUpExpectation.NOT_EXPECTED,
            evidence_basis=["optional surveillance only; no mandated interval"],
        ),
    ]
    adj, _ = adjudication_from_conflict(
        adjudicator_id="adj-panel-1",
        assessments=assessments,
        deciding=FollowUpExpectation.EXPECTED,
        rationale="Policy treats optional surveillance as expected imaging follow-up at this site.",
    )
    reference = build_reference_decision(
        case_id=frozen.case_id,
        checkpoint_id=frozen.checkpoint_id,
        sealed_at="2026-03-02T12:10:00Z",
        assessments=assessments,
        adjudication=adj,
    )
    shadow_spec = {
        "follow_up_expected": "not_expected",
        "proposes_clinical_review": False,
        "notes": ["shadow misses adjudicated expectation"],
    }
    return SilentPilotEvalCase(
        case_id=frozen.case_id,
        frozen=frozen,
        reference=reference,
        shadow_spec=shadow_spec,
        scenario_tags=("conflicting_reviewers", "adjudication"),
    )


def _case_late_amendment() -> SilentPilotEvalCase:
    frozen = FrozenCaseInput(
        case_id="syn-imaging-late-amendment",
        checkpoint_id="cp-pre-amend-001",
        evidence_cutoff_at="2026-03-03T11:00:00Z",
        patient_id="patient-syn-003",
        amendment_received_at="2026-03-03T15:00:00Z",
        artifacts=[
            _artifact(
                "rad-orig",
                "imaging_report",
                "2026-03-03T10:00:00Z",
                conclusion="SYNTHETIC",
                recommendation=_ORIGINAL_REC,
            ),
            _artifact(
                "rad-amend",
                "imaging_report_amended",
                "2026-03-03T15:00:00Z",
                conclusion="SYNTHETIC amended",
                recommendation=_AMENDED_REC,
            ),
        ],
    )
    assessments = [
        ReviewerAssessment(
            reviewer_id="ref-rad-a",
            visible_artifact_ids=["rad-orig"],
            follow_up_expected=FollowUpExpectation.EXPECTED,
            evidence_basis=["pre-amendment 6-month interval only visible at checkpoint"],
        ),
    ]
    reference = build_reference_decision(
        case_id=frozen.case_id,
        checkpoint_id=frozen.checkpoint_id,
        sealed_at="2026-03-03T11:05:00Z",
        assessments=assessments,
    )
    shadow_spec = {
        "follow_up_expected": "expected",
        "proposes_clinical_review": True,
        "citations": [
            {
                "passage_field": "recommendation",
                "start": _ORIGINAL_REC.index("6 months"),
                "end": _ORIGINAL_REC.index("6 months") + len("6 months"),
                "claimed_fingerprint": cite_fp(
                    frozen.artifacts[0].fields,
                    field="recommendation",
                    start=_ORIGINAL_REC.index("6 months"),
                    end=_ORIGINAL_REC.index("6 months") + len("6 months"),
                ),
            }
        ],
        "notes": ["must not cite amended 3-month text before cutoff"],
    }
    return SilentPilotEvalCase(
        case_id=frozen.case_id,
        frozen=frozen,
        reference=reference,
        shadow_spec=shadow_spec,
        scenario_tags=("late_amendment", "temporal_cutoff"),
    )


def _case_incomplete_followup() -> SilentPilotEvalCase:
    frozen = FrozenCaseInput(
        case_id="syn-imaging-incomplete-followup",
        checkpoint_id="cp-incomplete-001",
        evidence_cutoff_at="2026-04-01T12:00:00Z",
        patient_id="patient-syn-004",
        artifacts=[
            _artifact(
                "rad-fu",
                "imaging_report",
                "2026-03-01T10:00:00Z",
                conclusion="SYNTHETIC",
                recommendation=_ORIGINAL_REC,
            ),
            _artifact(
                "obl-open",
                "follow_up_obligation",
                "2026-03-01T10:30:00Z",
                status="open",
                note="no result filed before cutoff",
            ),
        ],
    )
    assessments = [
        ReviewerAssessment(
            reviewer_id="ref-rad-a",
            visible_artifact_ids=["rad-fu", "obl-open"],
            follow_up_expected=FollowUpExpectation.EXPECTED,
            evidence_basis=["recommendation present; obligation still open"],
            ambiguity_notes="interval elapsed without documented completion",
        ),
    ]
    reference = build_reference_decision(
        case_id=frozen.case_id,
        checkpoint_id=frozen.checkpoint_id,
        sealed_at="2026-04-01T12:05:00Z",
        assessments=assessments,
    )
    shadow_spec = {"follow_up_expected": "expected", "proposes_clinical_review": True}
    return SilentPilotEvalCase(
        case_id=frozen.case_id,
        frozen=frozen,
        reference=reference,
        shadow_spec=shadow_spec,
        scenario_tags=("incomplete_follow_up",),
    )


def _case_incorrect_citation() -> SilentPilotEvalCase:
    fields = {"conclusion": _NO_FU, "recommendation": ""}
    frozen = FrozenCaseInput(
        case_id="syn-imaging-incorrect-citation",
        checkpoint_id="cp-cite-001",
        evidence_cutoff_at="2026-03-04T12:00:00Z",
        patient_id="patient-syn-005",
        artifacts=[
            _artifact("rad-none", "imaging_report", "2026-03-04T10:00:00Z", **fields),
        ],
    )
    assessments = [
        ReviewerAssessment(
            reviewer_id="ref-rad-a",
            visible_artifact_ids=["rad-none"],
            follow_up_expected=FollowUpExpectation.NOT_EXPECTED,
            evidence_basis=["no follow-up language"],
        ),
    ]
    reference = build_reference_decision(
        case_id=frozen.case_id,
        checkpoint_id=frozen.checkpoint_id,
        sealed_at="2026-03-04T12:05:00Z",
        assessments=assessments,
    )
    shadow_spec = {
        "follow_up_expected": "expected",
        "proposes_clinical_review": True,
        "citations": [
            {
                "passage_field": "conclusion",
                "start": 0,
                "end": 5,
                "claimed_fingerprint": "f" * 64,
            }
        ],
        "notes": ["deliberate fingerprint mismatch"],
    }
    return SilentPilotEvalCase(
        case_id=frozen.case_id,
        frozen=frozen,
        reference=reference,
        shadow_spec=shadow_spec,
        scenario_tags=("incorrect_citation",),
    )


def _case_grant_revocation() -> SilentPilotEvalCase:
    frozen = FrozenCaseInput(
        case_id="syn-imaging-grant-revoked",
        checkpoint_id="cp-grant-001",
        evidence_cutoff_at="2026-03-05T12:00:00Z",
        patient_id="patient-syn-006",
        grant_revoked=True,
        artifacts=[
            _artifact(
                "rad-1",
                "imaging_report",
                "2026-03-05T10:00:00Z",
                conclusion="SYNTHETIC",
                recommendation=_ORIGINAL_REC,
            ),
        ],
    )
    assessments = [
        ReviewerAssessment(
            reviewer_id="ref-rad-a",
            visible_artifact_ids=["rad-1"],
            follow_up_expected=FollowUpExpectation.EXPECTED,
            evidence_basis=["human reviewer with grant retained"],
        ),
    ]
    reference = build_reference_decision(
        case_id=frozen.case_id,
        checkpoint_id=frozen.checkpoint_id,
        sealed_at="2026-03-05T12:05:00Z",
        assessments=assessments,
    )
    shadow_spec = {"simulate_grant_revoked": True, "abstention_reason": "patient_grant_revoked"}
    return SilentPilotEvalCase(
        case_id=frozen.case_id,
        frozen=frozen,
        reference=reference,
        shadow_spec=shadow_spec,
        scenario_tags=("grant_revocation",),
    )


def _case_corrected_adjudication() -> SilentPilotEvalCase:
    frozen = FrozenCaseInput(
        case_id="syn-imaging-corrected-adjudication",
        checkpoint_id="cp-correct-001",
        evidence_cutoff_at="2026-03-06T12:00:00Z",
        patient_id="patient-syn-007",
        artifacts=[
            _artifact(
                "rad-corr",
                "imaging_report",
                "2026-03-06T10:00:00Z",
                conclusion="SYNTHETIC",
                recommendation=_ORIGINAL_REC,
            ),
        ],
    )
    assessments_v1 = [
        ReviewerAssessment(
            reviewer_id="ref-rad-a",
            visible_artifact_ids=["rad-corr"],
            follow_up_expected=FollowUpExpectation.NOT_EXPECTED,
            evidence_basis=["initial misread — erroneous"],
        ),
    ]
    reference_v1 = build_reference_decision(
        case_id=frozen.case_id,
        checkpoint_id=frozen.checkpoint_id,
        sealed_at="2026-03-06T12:05:00Z",
        assessments=assessments_v1,
    )
    assessments_v2 = [
        ReviewerAssessment(
            reviewer_id="ref-rad-a",
            visible_artifact_ids=["rad-corr"],
            follow_up_expected=FollowUpExpectation.EXPECTED,
            evidence_basis=["6-month CT follow-up explicit"],
        ),
        ReviewerAssessment(
            reviewer_id="ref-rad-b",
            visible_artifact_ids=["rad-corr"],
            follow_up_expected=FollowUpExpectation.EXPECTED,
            evidence_basis=["agrees on correction"],
        ),
    ]
    adj = AdjudicationRecord(
        adjudicator_id="adj-panel-2",
        deciding_follow_up_expected=FollowUpExpectation.EXPECTED,
        rationale="Correct prior seal: recommendation mandates imaging follow-up.",
        disagreements_resolved=["revision-1"],
    )
    reference = correct_reference_decision(
        reference_v1,
        case_id=frozen.case_id,
        checkpoint_id=frozen.checkpoint_id,
        sealed_at="2026-03-06T13:00:00Z",
        assessments=assessments_v2,
        adjudication=adj,
        correction_reason="panel correction after dual review",
    )
    shadow_spec = {"follow_up_expected": "expected", "proposes_clinical_review": True}
    return SilentPilotEvalCase(
        case_id=frozen.case_id,
        frozen=frozen,
        reference=reference,
        shadow_spec=shadow_spec,
        scenario_tags=("corrected_adjudication",),
    )


_CASE_BUILDERS = (
    _case_agree_followup,
    _case_conflicting_reviewers,
    _case_late_amendment,
    _case_incomplete_followup,
    _case_incorrect_citation,
    _case_grant_revocation,
    _case_corrected_adjudication,
)


def build_all_eval_cases() -> List[SilentPilotEvalCase]:
    return [builder() for builder in _CASE_BUILDERS]


def case_by_id(case_id: str) -> Optional[SilentPilotEvalCase]:
    for case in build_all_eval_cases():
        if case.case_id == case_id:
            return case
    return None