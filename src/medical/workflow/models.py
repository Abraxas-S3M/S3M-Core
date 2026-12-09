"""Persistence-facing workflow enums — review impacts are separate from decision acceptance."""

from __future__ import annotations

from enum import Enum


class EvidenceRole(str, Enum):
    SUPPORTING = "supporting"
    CONTRADICTING = "contradicting"


class FindingReviewState(str, Enum):
    APPROVED = "approved"
    PENDING_REVIEW = "pending_review"
    DEFERRED = "deferred"
    DISMISSED = "dismissed"


class SpecialistProposalState(str, Enum):
    """UI-visible proposal comparison lifecycle for clinician review."""

    PENDING_COMPARISON = "pending_comparison"
    READY = "ready"
    STALE_EVIDENCE = "stale_evidence"
    RESTRICTED_EVIDENCE = "restricted_evidence"
    ABSTAINED = "specialist_abstention"
    COMPLETED_REVIEW = "completed_review"


class ComparisonDisposition(str, Enum):
    ALIGNS_WITH_SOURCE = "aligns_with_source"
    DISAGREES_WITH_PEER = "disagrees_with_peer"
    DISAGREES_WITH_SOURCE = "disagrees_with_source"
    INCONCLUSIVE = "inconclusive"


class ClinicianReviewAction(str, Enum):
    ACCEPT = "accept"
    CORRECT = "correct"
    DEFER = "defer"
    REQUEST_EVIDENCE = "request_evidence"
    DISMISS = "dismiss"


class RouteDecisionStatus(str, Enum):
    OPEN = "open"
    COMPLETED = "completed"
    RECONSIDERATION = "reconsideration"


class ImpactReasonCode(str, Enum):
    SUPPORTING_EVIDENCE_CHANGED = "supporting_evidence_changed"
    CONTRADICTING_EVIDENCE_CHANGED = "contradicting_evidence_changed"
    SOURCE_INVALIDATED = "source_invalidated"
    CITED_PASSAGE_REMOVED = "cited_passage_removed"
    EVIDENCE_UNRESOLVED = "evidence_unresolved"


class AmendmentProcessingState(str, Enum):
    COMPLETE = "complete"
    IMPACTS_PENDING = "impacts_pending"