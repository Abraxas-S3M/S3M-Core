"""Citation verification against immutable evidence revisions — UTF-32 code unit offsets."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any, Optional

# MEDX cites free text using Unicode code point indices [start, end) into the stored passage.
OFFSET_UNIT = "unicode_codepoint"


@dataclass(frozen=True)
class TextSpanLocator:
    passage_field: str
    start: int
    end: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": "text_span",
            "passage_field": self.passage_field,
            "start": self.start,
            "end": self.end,
            "offset_unit": OFFSET_UNIT,
        }


@dataclass(frozen=True)
class FieldLocator:
    json_pointer: str

    def to_dict(self) -> dict[str, Any]:
        return {"kind": "field", "json_pointer": self.json_pointer}


def extract_passage_text(payload: dict[str, Any], field: str) -> str:
    value = payload.get(field)
    if not isinstance(value, str):
        raise ValueError(f"passage field {field!r} is not text")
    return value


def span_fingerprint(text: str, *, start: int, end: int) -> str:
    if start < 0 or end < start or end > len(text):
        raise ValueError("span out of bounds")
    cited = text[start:end]
    material = f"{OFFSET_UNIT}:{start}:{end}:".encode("utf-8") + cited.encode("utf-8")
    return hashlib.sha256(material).hexdigest()


@dataclass(frozen=True)
class CitationValidation:
    valid: bool
    code: str
    message: str
    expected_fingerprint: Optional[str] = None
    resolved_excerpt: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "valid": self.valid,
            "code": self.code,
            "message": self.message,
            "expected_fingerprint": self.expected_fingerprint,
            "resolved_excerpt": self.resolved_excerpt,
            "offset_unit": OFFSET_UNIT,
        }


def verify_text_span_citation(
    payload: dict[str, Any],
    *,
    passage_field: str,
    start: int,
    end: int,
    claimed_fingerprint: str,
) -> CitationValidation:
    try:
        text = extract_passage_text(payload, passage_field)
    except ValueError as exc:
        return CitationValidation(False, "passage_missing", str(exc))

    try:
        expected = span_fingerprint(text, start=start, end=end)
    except ValueError as exc:
        return CitationValidation(False, "span_out_of_bounds", str(exc), resolved_excerpt=None)

    excerpt = text[start:end]
    if claimed_fingerprint != expected:
        return CitationValidation(
            False,
            "fingerprint_mismatch",
            "cited span does not match verification fingerprint",
            expected_fingerprint=expected,
            resolved_excerpt=excerpt,
        )
    return CitationValidation(True, "ok", "citation resolved", expected_fingerprint=expected, resolved_excerpt=excerpt)


def locator_from_dict(data: dict[str, Any]) -> dict[str, Any]:
    return dict(data)