"""Deterministic radiology source comparator — cited-field diff with lifecycle awareness."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from typing import Optional

from src.medical.workflow.constants import COMPARATOR_VERSION, NORMALIZATION_RULES_DOC


class ComparisonKind(str, Enum):
    UNCHANGED = "unchanged"
    FORMATTING_ONLY = "formatting_only"
    SUBSTANTIVE = "substantive"
    REMOVED_OR_WITHDRAWN = "removed_or_withdrawn"
    UNRESOLVED_MAPPING = "unresolved_mapping"


class SourceLifecycle(str, Enum):
    ACTIVE = "active"
    ENTERED_IN_ERROR = "entered_in_error"
    WITHDRAWN = "withdrawn"


_HORIZONTAL_WS = re.compile(r"[ \t]+")


def normalize_layout_whitespace(text: str) -> str:
    """Apply only the documented layout rules — preserves clinical tokens verbatim."""
    unified = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = []
    for line in unified.split("\n"):
        trimmed = line.rstrip(" \t")
        collapsed = _HORIZONTAL_WS.sub(" ", trimmed)
        lines.append(collapsed)
    return "\n".join(lines).strip()


def _extract_field(body: dict[str, str], field_path: str) -> Optional[str]:
    if field_path not in body:
        return None
    value = body[field_path]
    return value if isinstance(value, str) else None


def _locate_span(field_text: str, span_anchor: Optional[str]) -> tuple[Optional[str], bool]:
    """Return cited passage and whether mapping is ambiguous (anchor appears more than once)."""
    if not span_anchor:
        return field_text, False
    count = field_text.count(span_anchor)
    if count == 0:
        return None, False
    if count > 1:
        return None, True
    return span_anchor, False


@dataclass(frozen=True)
class FieldComparison:
    kind: ComparisonKind
    field_path: str
    before_passage: Optional[str]
    after_passage: Optional[str]
    lifecycle_invalidation: bool
    comparator_version: str
    normalization_rules: str
    notes: str = ""

    def to_dict(self) -> dict[str, object]:
        return {
            "kind": self.kind.value,
            "field_path": self.field_path,
            "before_passage": self.before_passage,
            "after_passage": self.after_passage,
            "lifecycle_invalidation": self.lifecycle_invalidation,
            "comparator_version": self.comparator_version,
            "normalization_rules": self.normalization_rules,
            "notes": self.notes,
        }


def compare_cited_field(
    *,
    predecessor_fields: dict[str, str],
    successor_fields: dict[str, str],
    field_path: str,
    span_anchor: Optional[str],
    predecessor_lifecycle: SourceLifecycle,
    successor_lifecycle: SourceLifecycle,
) -> FieldComparison:
    """Compare one cited dependency between committed source revisions."""
    lifecycle_invalidation = (
        predecessor_lifecycle != successor_lifecycle
        and successor_lifecycle in (SourceLifecycle.ENTERED_IN_ERROR, SourceLifecycle.WITHDRAWN)
    )

    before_field = _extract_field(predecessor_fields, field_path)
    after_field = _extract_field(successor_fields, field_path)

    if before_field is None and after_field is None:
        kind = ComparisonKind.UNRESOLVED_MAPPING
        return FieldComparison(
            kind=kind,
            field_path=field_path,
            before_passage=None,
            after_passage=None,
            lifecycle_invalidation=lifecycle_invalidation,
            comparator_version=COMPARATOR_VERSION,
            normalization_rules=NORMALIZATION_RULES_DOC,
            notes="cited_field_missing_in_both_revisions",
        )

    before_passage, before_ambiguous = _locate_span(before_field or "", span_anchor)
    after_passage, after_ambiguous = _locate_span(after_field or "", span_anchor)

    if before_ambiguous or after_ambiguous:
        return FieldComparison(
            kind=ComparisonKind.UNRESOLVED_MAPPING,
            field_path=field_path,
            before_passage=before_passage,
            after_passage=after_passage,
            lifecycle_invalidation=lifecycle_invalidation,
            comparator_version=COMPARATOR_VERSION,
            normalization_rules=NORMALIZATION_RULES_DOC,
            notes="ambiguous_span_anchor",
        )

    if lifecycle_invalidation:
        return FieldComparison(
            kind=ComparisonKind.REMOVED_OR_WITHDRAWN,
            field_path=field_path,
            before_passage=before_passage,
            after_passage=after_passage,
            lifecycle_invalidation=True,
            comparator_version=COMPARATOR_VERSION,
            normalization_rules=NORMALIZATION_RULES_DOC,
            notes=f"source_marked_{successor_lifecycle.value}",
        )

    if span_anchor and before_passage is not None and after_passage is None:
        return FieldComparison(
            kind=ComparisonKind.REMOVED_OR_WITHDRAWN,
            field_path=field_path,
            before_passage=before_passage,
            after_passage=None,
            lifecycle_invalidation=False,
            comparator_version=COMPARATOR_VERSION,
            normalization_rules=NORMALIZATION_RULES_DOC,
            notes="cited_passage_removed",
        )

    if before_passage is None or after_passage is None:
        return FieldComparison(
            kind=ComparisonKind.UNRESOLVED_MAPPING,
            field_path=field_path,
            before_passage=before_passage,
            after_passage=after_passage,
            lifecycle_invalidation=False,
            comparator_version=COMPARATOR_VERSION,
            normalization_rules=NORMALIZATION_RULES_DOC,
            notes="passage_not_verifiable",
        )

    if before_passage == after_passage:
        kind = ComparisonKind.UNCHANGED
    else:
        norm_before = normalize_layout_whitespace(before_passage)
        norm_after = normalize_layout_whitespace(after_passage)
        if norm_before == norm_after:
            kind = ComparisonKind.FORMATTING_ONLY
        else:
            kind = ComparisonKind.SUBSTANTIVE

    return FieldComparison(
        kind=kind,
        field_path=field_path,
        before_passage=before_passage,
        after_passage=after_passage,
        lifecycle_invalidation=False,
        comparator_version=COMPARATOR_VERSION,
        normalization_rules=NORMALIZATION_RULES_DOC,
    )