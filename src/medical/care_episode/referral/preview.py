"""Minimally scoped referral previews — control resolvable evidence links per team."""

from __future__ import annotations

from typing import Any, Dict, List, Tuple

from src.medical.care_episode.referral.policy import CareEpisodeReferralPolicy
from src.medical.workflow.principal import MedxWorkflowPrincipal


def _namespace_for_source(source_id: str) -> str:
    return (source_id or "").split(":", 1)[0] if ":" in (source_id or "") else str(source_id)


def build_scoped_preview(
    *,
    policy: CareEpisodeReferralPolicy,
    principal: MedxWorkflowPrincipal,
    export_preview: Dict[str, Any],
    audience: str,
) -> Dict[str, Any]:
    """
    audience: "sending" | "receiving"
    Returns a reduced receiver_payload plus link resolution metadata.
    """
    allowed_ns = (
        policy.sender_resolvable_namespaces
        if audience == "sending"
        else policy.receiver_resolvable_namespaces
    )
    payload = dict(export_preview.get("receiver_payload") or {})
    links: List[Dict[str, Any]] = list(payload.get("evidence_links") or [])
    if not links:
        sources = list(payload.get("source_versions") or [])
        links = [
            {
                "link_id": f"src-{idx}",
                "source_id": str(row.get("source_id") or ""),
                "revision_id": str(row.get("revision_id") or ""),
            }
            for idx, row in enumerate(sources)
        ]
    resolved: List[Dict[str, Any]] = []
    withheld: List[str] = []
    for link in links:
        source_id = str(link.get("source_id") or "")
        ns = _namespace_for_source(source_id)
        if not principal.allows_source(source_id) and "*" not in principal.source_grants:
            withheld.append(link.get("link_id") or source_id)
            continue
        if ns not in allowed_ns and "*" not in allowed_ns:
            withheld.append(link.get("link_id") or source_id)
            continue
        resolved.append({**link, "resolvable": True})
    slim = {
        k: payload[k]
        for k in (
            "synthetic_label",
            "reviewed_finding_summary",
            "accountable_owner_id",
            "follow_up_status",
            "case_checkpoint_id",
        )
        if k in payload
    }
    slim["evidence_links"] = resolved
    slim["withheld_link_ids"] = withheld
    slim["audience"] = audience
    return {
        "preview": slim,
        "resolved_link_count": len(resolved),
        "withheld_link_ids": withheld,
        "evidence_summary_digest": export_preview.get("receiver_payload_digest"),
    }