"""Persistence-facing workflow enums — review impacts are separate from decision acceptance."""

from __future__ import annotations

from enum import Enum


class EvidenceRole(str, Enum):
    SUPPORTING = "supporting"
    CONTRADICTING = "contradicting"


class FindingReviewState(str, Enum):
    APPROVED = "approved"
    PENDING_REVIEW = "pending_review"


class ImpactReasonCode(str, Enum):
    SUPPORTING_EVIDENCE_CHANGED = "supporting_evidence_changed"
    CONTRADICTING_EVIDENCE_CHANGED = "contradicting_evidence_changed"
    SOURCE_INVALIDATED = "source_invalidated"
    CITED_PASSAGE_REMOVED = "cited_passage_removed"
    EVIDENCE_UNRESOLVED = "evidence_unresolved"


class AmendmentProcessingState(str, Enum):
    COMPLETE = "complete"
    IMPACTS_PENDING = "impacts_pending"