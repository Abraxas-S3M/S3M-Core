"""Radiology workflow comparator versioning and documented normalization rules."""

from __future__ import annotations

# Bump when comparison semantics change; persisted on every review impact.
COMPARATOR_VERSION = "medx.radiology_comparator.v1"

# Allowed layout/whitespace normalization (documented contract — not semantic rewriting).
NORMALIZATION_RULES_DOC = (
    "Normalize CRLF/CR to LF; strip trailing spaces per line; collapse internal "
    "horizontal whitespace within each line to a single ASCII space; trim leading/trailing "
    "document whitespace. Wording, digits, units, and punctuation are never altered."
)