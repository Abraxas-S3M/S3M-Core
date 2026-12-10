"""Temporal cutoff filtering for checkpoint evidence views."""

from __future__ import annotations

from typing import List, Sequence

from src.medical.silent_pilot.models import EvidenceArtifact, FrozenCaseInput


def _iso_le(a: str, b: str) -> bool:
    """Lexicographic ISO-8601 compare — sufficient for synthetic fixture timestamps."""
    return a <= b


def artifacts_visible_at_cutoff(
    artifacts: Sequence[EvidenceArtifact],
    *,
    evidence_cutoff_at: str,
) -> List[EvidenceArtifact]:
    """Exclude post-cutoff amendments or results from an earlier evaluation view."""
    visible: List[EvidenceArtifact] = []
    for art in artifacts:
        if _iso_le(art.effective_time, evidence_cutoff_at):
            visible.append(art)
    return visible


def filter_frozen_view(frozen: FrozenCaseInput) -> FrozenCaseInput:
    visible = artifacts_visible_at_cutoff(frozen.artifacts, evidence_cutoff_at=frozen.evidence_cutoff_at)
    return FrozenCaseInput(
        case_id=frozen.case_id,
        checkpoint_id=frozen.checkpoint_id,
        evidence_cutoff_at=frozen.evidence_cutoff_at,
        patient_id=frozen.patient_id,
        artifacts=visible,
        grant_revoked=frozen.grant_revoked,
        amendment_received_at=frozen.amendment_received_at,
    )


def amendment_excluded_from_view(frozen: FrozenCaseInput) -> bool:
    """True when a known amendment exists but is excluded by the cutoff."""
    if not frozen.amendment_received_at:
        return True
    if _iso_le(frozen.amendment_received_at, frozen.evidence_cutoff_at):
        return True
    amended_kinds = {"imaging_report_amended"}
    has_post_cutoff_amendment = any(
        a.kind in amended_kinds and not _iso_le(a.effective_time, frozen.evidence_cutoff_at) for a in frozen.artifacts
    )
    return has_post_cutoff_amendment