"""Upstream catalog audits — metadata only; complements operator clone manifests."""

from __future__ import annotations

from typing import Any, Dict, List

from src.medical.config import list_upstream_audits, load_sources_catalog


def audit_report() -> Dict[str, Any]:
    catalog = load_sources_catalog()
    audits = list_upstream_audits()
    by_name = {str(a.get("name") or ""): a for a in audits}
    merged: List[Dict[str, Any]] = []
    for row in catalog.get("source_repos") or []:
        if not isinstance(row, dict):
            continue
        name = str(row.get("name") or "")
        audit = by_name.get(name) or {}
        merged.append(
            {
                "name": name,
                "url": row.get("url"),
                "purpose": row.get("purpose"),
                "upstream_commit": row.get("upstream_commit"),
                "license_review": row.get("license_review"),
                "audit": audit,
            }
        )
    verified = sum(1 for m in merged if (m.get("audit") or {}).get("commit_verified"))
    return {
        "stage": str(catalog.get("stage") or ""),
        "audit_count": len(merged),
        "commits_verified": verified,
        "upstream_execution": False,
        "repositories": merged,
    }