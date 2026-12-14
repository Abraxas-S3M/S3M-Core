"""MX-54 patient /me API constants — synthetic rehearsal only."""

from __future__ import annotations

DRAFT_NOTICE = "DRAFT — not a clinical decision; clinician review required"
RELEASED_LABEL = "RELEASED — clinician approved for patient view"
EXECUTION_ENABLED = False

ME_RELEASE_KINDS = frozenset(
    {
        "health_report",
        "after_visit_summary",
        "care_plan",
        "precision_summary",
    }
)
