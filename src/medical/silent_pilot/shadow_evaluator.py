"""Compare deterministic baseline and shadow candidates on frozen checkpoint inputs."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Mapping, Optional, Sequence

from src.medical.silent_pilot.constants import BASELINE_ENGINE, SHADOW_ENGINE
from src.medical.silent_pilot.evidence_view import amendment_excluded_from_view, filter_frozen_view
from src.medical.silent_pilot.models import (
    AssistOutput,
    CaseComparisonResult,
    CitationClaim,
    FollowUpExpectation,
    FrozenCaseInput,
    SealedReferenceDecision,
)
from src.medical.workflow.citation import span_fingerprint, verify_text_span_citation

_FOLLOW_UP_PATTERN = re.compile(
    r"(follow[- ]?up|repeat\s+(CT|XR|MR|imaging|scan))",
    re.IGNORECASE,
)


def _primary_report_payload(artifacts: Sequence[Any]) -> Dict[str, str]:
    for art in artifacts:
        if art.kind == "imaging_report":
            return dict(art.fields)
    for art in artifacts:
        if art.kind == "imaging_report_amended":
            continue
        if "conclusion" in art.fields or "recommendation" in art.fields:
            return dict(art.fields)
    return {}


def _detect_follow_up_from_text(fields: Mapping[str, str]) -> FollowUpExpectation:
    combined = " ".join(str(fields.get(k, "")) for k in ("conclusion", "recommendation", "body"))
    if not combined.strip():
        return FollowUpExpectation.UNRESOLVED
    if _FOLLOW_UP_PATTERN.search(combined):
        return FollowUpExpectation.EXPECTED
    return FollowUpExpectation.NOT_EXPECTED


def _validate_citations(
    fields: Mapping[str, str],
    citations: Sequence[CitationClaim],
) -> tuple[int, int]:
    valid = 0
    total = len(citations)
    payload = dict(fields)
    for cite in citations:
        result = verify_text_span_citation(
            payload,
            passage_field=cite.passage_field,
            start=cite.start,
            end=cite.end,
            claimed_fingerprint=cite.claimed_fingerprint,
        )
        if result.valid:
            valid += 1
    return valid, total


def build_citation_fingerprint(fields: Mapping[str, str], *, field: str, start: int, end: int) -> str:
    text = str(fields.get(field, ""))
    return span_fingerprint(text, start=start, end=end)


def evaluate_deterministic_baseline(frozen: FrozenCaseInput) -> AssistOutput:
    """Rule-based baseline aligned with engineering deterministic_baseline_v1."""
    view = filter_frozen_view(frozen)
    if frozen.grant_revoked:
        return AssistOutput(
            engine_id=BASELINE_ENGINE,
            follow_up_expected=FollowUpExpectation.UNRESOLVED,
            proposes_clinical_review=False,
            abstained=True,
            abstention_reason="patient_grant_revoked",
            citations=[],
            amendment_timing_ok=amendment_excluded_from_view(frozen),
            notes=["baseline abstains when grant revoked"],
        )

    fields = _primary_report_payload(view.artifacts)
    expectation = _detect_follow_up_from_text(fields)
    proposes_review = expectation == FollowUpExpectation.EXPECTED

    citations: List[CitationClaim] = []
    text_field = "recommendation" if fields.get("recommendation") else "conclusion"
    text = str(fields.get(text_field, ""))
    if text and expectation == FollowUpExpectation.EXPECTED:
        match = _FOLLOW_UP_PATTERN.search(text)
        if match:
            start, end = match.start(), match.end()
            citations.append(
                CitationClaim(
                    passage_field=text_field,
                    start=start,
                    end=end,
                    claimed_fingerprint=build_citation_fingerprint(fields, field=text_field, start=start, end=end),
                )
            )

    return AssistOutput(
        engine_id=BASELINE_ENGINE,
        follow_up_expected=expectation,
        proposes_clinical_review=proposes_review,
        abstained=expectation == FollowUpExpectation.UNRESOLVED,
        abstention_reason="insufficient_text" if expectation == FollowUpExpectation.UNRESOLVED else None,
        citations=citations,
        amendment_timing_ok=amendment_excluded_from_view(frozen),
    )


def evaluate_shadow_candidate(
    frozen: FrozenCaseInput,
    *,
    shadow_spec: Mapping[str, Any],
) -> AssistOutput:
    """Evaluate a fixture-defined shadow candidate on the same frozen view."""
    view = filter_frozen_view(frozen)
    fields = _primary_report_payload(view.artifacts)

    if frozen.grant_revoked or shadow_spec.get("simulate_grant_revoked"):
        return AssistOutput(
            engine_id=SHADOW_ENGINE,
            follow_up_expected=FollowUpExpectation.UNRESOLVED,
            proposes_clinical_review=False,
            abstained=True,
            abstention_reason=str(shadow_spec.get("abstention_reason") or "grant_revoked"),
            citations=[],
            amendment_timing_ok=amendment_excluded_from_view(frozen),
        )

    abstained = bool(shadow_spec.get("abstain"))
    exp_raw = shadow_spec.get("follow_up_expected")
    if abstained:
        expectation = FollowUpExpectation.UNRESOLVED
    elif exp_raw:
        expectation = FollowUpExpectation(str(exp_raw))
    else:
        expectation = _detect_follow_up_from_text(fields)

    cites: List[CitationClaim] = []
    for raw in shadow_spec.get("citations") or []:
        if not isinstance(raw, dict):
            continue
        cites.append(
            CitationClaim(
                passage_field=str(raw["passage_field"]),
                start=int(raw["start"]),
                end=int(raw["end"]),
                claimed_fingerprint=str(raw["claimed_fingerprint"]),
            )
        )

    proposes_review = bool(shadow_spec.get("proposes_clinical_review", expectation == FollowUpExpectation.EXPECTED))

    return AssistOutput(
        engine_id=SHADOW_ENGINE,
        follow_up_expected=expectation,
        proposes_clinical_review=proposes_review,
        abstained=abstained,
        abstention_reason=shadow_spec.get("abstention_reason") if abstained else None,
        citations=cites,
        amendment_timing_ok=amendment_excluded_from_view(frozen),
        notes=list(shadow_spec.get("notes") or []),
    )


def _matches_reference(output: AssistOutput, reference: SealedReferenceDecision) -> bool:
    if reference.follow_up_expected == FollowUpExpectation.UNRESOLVED:
        return output.follow_up_expected == FollowUpExpectation.UNRESOLVED
    return output.follow_up_expected == reference.follow_up_expected


def _false_review_item(output: AssistOutput, reference: SealedReferenceDecision) -> bool:
    if reference.follow_up_expected == FollowUpExpectation.NOT_EXPECTED and output.proposes_clinical_review:
        return True
    if reference.follow_up_expected == FollowUpExpectation.EXPECTED and output.abstained:
        return False
    return output.proposes_clinical_review and reference.follow_up_expected == FollowUpExpectation.UNRESOLVED


def compare_case(
    frozen: FrozenCaseInput,
    *,
    reference: SealedReferenceDecision,
    shadow_spec: Mapping[str, Any],
) -> CaseComparisonResult:
    baseline = evaluate_deterministic_baseline(frozen)
    shadow = evaluate_shadow_candidate(frozen, shadow_spec=shadow_spec)
    view_fields = _primary_report_payload(filter_frozen_view(frozen).artifacts)

    cv_b, ct_b = _validate_citations(view_fields, baseline.citations)
    cv_s, ct_s = _validate_citations(view_fields, shadow.citations)

    unresolved = (
        reference.follow_up_expected == FollowUpExpectation.UNRESOLVED
        or any(a.follow_up_expected == FollowUpExpectation.UNRESOLVED for a in reference.reviewer_assessments)
        or any(a.ambiguity_notes for a in reference.reviewer_assessments)
    )

    return CaseComparisonResult(
        case_id=frozen.case_id,
        frozen_input=frozen,
        reference=reference,
        baseline=baseline,
        shadow=shadow,
        follow_up_match_baseline=_matches_reference(baseline, reference),
        follow_up_match_shadow=_matches_reference(shadow, reference),
        false_review_baseline=_false_review_item(baseline, reference),
        false_review_shadow=_false_review_item(shadow, reference),
        citation_valid_baseline=cv_b,
        citation_total_baseline=ct_b,
        citation_valid_shadow=cv_s,
        citation_total_shadow=ct_s,
        unresolved_at_checkpoint=unresolved,
    )


class MedxShadowEvaluator:
    """Existing shadow evaluation entry point — engineering surfaces only."""

    def compare(
        self,
        frozen: FrozenCaseInput,
        *,
        reference: SealedReferenceDecision,
        shadow_spec: Mapping[str, Any],
    ) -> CaseComparisonResult:
        return compare_case(frozen, reference=reference, shadow_spec=shadow_spec)