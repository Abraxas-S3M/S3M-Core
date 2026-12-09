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


def _json_pointer_get(node: Any, pointer: str) -> Any:
    """Resolve RFC6901-style pointer against a FHIR resource dict (fail closed on escape)."""
    if not pointer.startswith("/"):
        raise ValueError("json_pointer must start with /")
    if pointer == "/":
        return node
    cur = node
    for part in pointer.lstrip("/").split("/"):
        if not isinstance(cur, dict):
            raise KeyError(f"cannot traverse {pointer!r}")
        key = part.replace("~1", "/").replace("~0", "~")
        if key not in cur:
            raise KeyError(f"missing segment {key!r} in {pointer!r}")
        cur = cur[key]
    return cur


@dataclass(frozen=True)
class ResolvedAnchor:
    resource_type: str
    resource_id: str
    resource_path: str
    field_locator: dict[str, Any]
    value: Any

    def anchor_path(self) -> str:
        return self.resource_path


def find_resources(bundle: dict[str, Any], *, resource_type: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for entry in bundle.get("entry") or []:
        res = (entry or {}).get("resource") or {}
        if str(res.get("resourceType") or "") == resource_type:
            out.append(res)
    return out


def resolve_field_anchor(
    bundle: dict[str, Any],
    *,
    resource_type: str,
    resource_id: str,
    json_pointer: str,
) -> ResolvedAnchor:
    """Map an immutable resource revision + field path to the cited value."""
    matches = [
        res
        for res in find_resources(bundle, resource_type=resource_type)
        if str(res.get("id") or "") == resource_id
    ]
    if not matches:
        raise ValueError(f"resource {resource_type}/{resource_id} not in bundle")
    resource = matches[0]
    value = _json_pointer_get(resource, json_pointer)
    path = f"{resource_type}/{resource_id}"
    return ResolvedAnchor(
        resource_type=resource_type,
        resource_id=resource_id,
        resource_path=path,
        field_locator={"kind": "field", "json_pointer": json_pointer},
        value=value,
    )


def match_anchors_for_path(
    anchors: list[dict[str, Any]], *, resource_path: str, json_pointer: str
) -> list[dict[str, Any]]:
    """Detect ambiguous locator collisions across resources in one snapshot."""
    matches: list[dict[str, Any]] = []
    for anchor in anchors:
        loc = anchor.get("field_locator") or {}
        if str(anchor.get("resource_path") or "") != resource_path:
            continue
        if str(loc.get("json_pointer") or "") != json_pointer:
            continue
        matches.append(anchor)
    return matches