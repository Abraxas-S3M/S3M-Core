"""Unit tests for deterministic radiology cited-field comparator."""

from __future__ import annotations

from src.medical.workflow.comparator import ComparisonKind, SourceLifecycle, compare_cited_field


def test_whitespace_only_change() -> None:
    before = {"recommendation": "Follow up in  6 months."}
    after = {"recommendation": "Follow up in 6 months."}
    result = compare_cited_field(
        predecessor_fields=before,
        successor_fields=after,
        field_path="recommendation",
        span_anchor=None,
        predecessor_lifecycle=SourceLifecycle.ACTIVE,
        successor_lifecycle=SourceLifecycle.ACTIVE,
    )
    assert result.kind == ComparisonKind.FORMATTING_ONLY


def test_substantive_number_change() -> None:
    before = {"recommendation": "Follow up in 6 months."}
    after = {"recommendation": "Follow up in 3 months."}
    result = compare_cited_field(
        predecessor_fields=before,
        successor_fields=after,
        field_path="recommendation",
        span_anchor=None,
        predecessor_lifecycle=SourceLifecycle.ACTIVE,
        successor_lifecycle=SourceLifecycle.ACTIVE,
    )
    assert result.kind == ComparisonKind.SUBSTANTIVE


def test_entered_in_error_with_unchanged_text() -> None:
    text = "No acute findings."
    fields = {"impression": text}
    result = compare_cited_field(
        predecessor_fields=fields,
        successor_fields=fields,
        field_path="impression",
        span_anchor=None,
        predecessor_lifecycle=SourceLifecycle.ACTIVE,
        successor_lifecycle=SourceLifecycle.ENTERED_IN_ERROR,
    )
    assert result.kind == ComparisonKind.REMOVED_OR_WITHDRAWN
    assert result.lifecycle_invalidation is True


def test_ambiguous_repeated_anchor() -> None:
    body = "nodule noted. repeat: nodule noted."
    result = compare_cited_field(
        predecessor_fields={"body": body},
        successor_fields={"body": body.replace("noted", "seen", 1)},
        field_path="body",
        span_anchor="nodule noted",
        predecessor_lifecycle=SourceLifecycle.ACTIVE,
        successor_lifecycle=SourceLifecycle.ACTIVE,
    )
    assert result.kind == ComparisonKind.UNRESOLVED_MAPPING
