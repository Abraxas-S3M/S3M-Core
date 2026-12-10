"""Authorization filtering for outbound summary — restricted sources never appear in receiver payloads."""

from __future__ import annotations

import os
from typing import Any, Dict, List, Mapping

from src.medical.redaction import is_restricted_finding, redact_text_surface
from src.medical.workflow.principal import MedxWorkflowPrincipal

_REVOKED_KEY = "S3M_MEDX_REVOKED_EVIDENCE_IDS"


def _revoked_revision_ids() -> set[str]:
    raw = (os.environ.get(_REVOKED_KEY) or "").strip()
    if not raw:
        return set()
    return {part.strip() for part in raw.split(",") if part.strip()}


def filter_source_versions_for_principal(
    principal: MedxWorkflowPrincipal,
    source_versions: List[Dict[str, Any]],
) -> tuple[List[Dict[str, Any]], List[str]]:
    """Drop sources the actor cannot read; record withhold reasons for clinician preview."""
    revoked = _revoked_revision_ids()
    visible: List[Dict[str, Any]] = []
    withheld: List[str] = []
    for row in source_versions:
        source_id = str(row.get("source_id") or "")
        revision_id = str(row.get("revision_id") or "")
        if revision_id in revoked:
            withheld.append(f"revoked:{revision_id}")
            continue
        if source_id and not principal.allows_source(source_id):
            withheld.append(f"denied_source:{source_id}")
            continue
        if bool(row.get("restricted")):
            withheld.append(f"restricted:{source_id}")
            continue
        visible.append(
            {
                "source_id": source_id,
                "revision_id": revision_id,
                "resource_type": row.get("resource_type"),
                "opaque_revision": row.get("opaque_revision"),
            }
        )
    return visible, withheld


def sanitize_review_summary(text: str, *, finding_meta: Mapping[str, Any] | None = None) -> str:
    if finding_meta and is_restricted_finding(finding_meta):
        return "[withheld restricted finding summary]"
    return redact_text_surface(text or "")


def build_authorized_document(
    principal: MedxWorkflowPrincipal,
    *,
    canonical: Mapping[str, Any],
    source_versions: List[Dict[str, Any]],
    finding_meta: Mapping[str, Any] | None,
) -> Dict[str, Any]:
    """Produce the clinician-visible / receiver-bound document after policy filtering."""
    visible_sources, withheld = filter_source_versions_for_principal(principal, source_versions)
    doc = dict(canonical)
    doc["source_versions"] = visible_sources
    doc["reviewed_finding_summary"] = sanitize_review_summary(
        str(canonical.get("reviewed_finding_summary") or ""),
        finding_meta=finding_meta,
    )
    if withheld:
        doc["_authorization_withheld"] = withheld
    return doc