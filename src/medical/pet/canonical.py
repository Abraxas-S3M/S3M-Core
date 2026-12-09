"""Canonical payload digest for immutable source revisions (versioned algorithm)."""

from __future__ import annotations

import hashlib
import json
from typing import Any

# Bump when canonical JSON rules change; stored on each revision for audit replay.
CANONICALIZATION_VERSION = 1


def canonical_json_bytes(payload: Any) -> bytes:
    """Stable UTF-8 JSON bytes: sorted keys, compact separators, ASCII escapes only."""
    text = json.dumps(payload, ensure_ascii=True, sort_keys=True, separators=(",", ":"), default=str)
    return text.encode("utf-8")


def semantic_digest(payload: Any, *, version: int = CANONICALIZATION_VERSION) -> str:
    material = f"v{version}:".encode("utf-8") + canonical_json_bytes(payload)
    return hashlib.sha256(material).hexdigest()