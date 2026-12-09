"""Strip restricted clinical evidence from operator-visible surfaces (fail closed on leaks)."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Mapping, MutableMapping

_RESTRICTED_MARKERS = ("restricted", "sensitive", "classified")

_RESTRICTED_ID_PATTERN = re.compile(r"RESTRICTED-[A-Za-z0-9_-]+")


def is_restricted_finding(record: Mapping[str, Any]) -> bool:
    if bool(record.get("restricted")):
        return True
    payload = record.get("payload")
    if isinstance(payload, dict) and payload.get("classification") in _RESTRICTED_MARKERS:
        return True
    return False


def redact_finding_for_brief(record: Mapping[str, Any]) -> Dict[str, Any] | None:
    if is_restricted_finding(record):
        return None
    return {
        "finding_id": record.get("finding_id"),
        "external_id": record.get("external_id"),
        "display_summary": record.get("display_summary"),
        "source_revision_key": record.get("source_revision_key"),
    }


def redact_text_surface(text: str) -> str:
    """Remove restricted identifier tokens from logs, errors, and audit excerpts."""
    return _RESTRICTED_ID_PATTERN.sub("[REDACTED]", text or "")


def public_inbox_counts(*, open_tasks: int, pending_deliveries: int) -> Dict[str, int]:
    return {"open_follow_up_tasks": open_tasks, "pending_deliveries": pending_deliveries}