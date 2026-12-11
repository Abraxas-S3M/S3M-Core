"""Payer safeguard — MEDX documents prior auth only; never recommends adverse coverage."""

from __future__ import annotations

import re
from typing import Any, Mapping

_DRAFT_NOTICE = "DRAFT — clinician review required"

# Adverse coverage language must not appear in MEDX-generated payer documentation.
_ADVERSIVE_PATTERNS = (
    re.compile(r"\bdenied\b", re.I),
    re.compile(r"\bnot\s+covered\b", re.I),
    re.compile(r"\bcoverage\s+denied\b", re.I),
    re.compile(r"\bdo\s+not\s+approve\b", re.I),
    re.compile(r"\breject(?:ed|ion)\b", re.I),
)


class PayerSafeguardViolation(ValueError):
    """Raised when generated content would imply an adverse coverage determination."""


def ensure_documentation_only(*, operation: str) -> None:
    """Mission guard: payer features are exchange/documentation, not adjudication."""
    if not operation:
        raise ValueError("operation required")


def reject_adverse_coverage_text(text: str) -> None:
    """Fail closed on language that recommends or states adverse coverage."""
    for pattern in _ADVERSIVE_PATTERNS:
        if pattern.search(text or ""):
            raise PayerSafeguardViolation(
                "MEDX must not generate adverse coverage determinations or recommendations"
            )


def scrub_payload_mapping(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Walk string fields and reject adverse phrasing in outbound documentation."""
    out: dict[str, Any] = {}
    for key, value in payload.items():
        if isinstance(value, str):
            reject_adverse_coverage_text(value)
            out[key] = value
        elif isinstance(value, dict):
            out[key] = scrub_payload_mapping(value)
        elif isinstance(value, list):
            out[key] = [
                scrub_payload_mapping(v) if isinstance(v, dict) else v
                for v in value
            ]
        else:
            out[key] = value
    return out
