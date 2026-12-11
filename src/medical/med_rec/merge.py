"""Merge medication rows that describe the same therapy across sources."""

from __future__ import annotations

import hashlib
from typing import Any, Dict, List, Tuple



def _merge_key(line: Dict[str, Any]) -> str:
    if line.get("is_supplement"):
        names = sorted(
            str(i.get("name") or "").lower()
            for i in (line.get("ingredients") or [])
            if isinstance(i, dict)
        )
        if names:
            return "supp:" + "|".join(names)
        return "supp:" + str(line.get("display_name") or "").lower()
    rxcui = line.get("rxcui")
    if rxcui:
        return f"rx:{rxcui}"
    return "name:" + str(line.get("normalized_display") or line.get("display_name") or "").lower()


def merge_source_lines(lines: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Return merged proposals plus merge audit (which source line ids collapsed)."""
    buckets: Dict[str, List[Dict[str, Any]]] = {}
    for line in lines:
        key = _merge_key(line)
        buckets.setdefault(key, []).append(line)

    merged: List[Dict[str, Any]] = []
    merge_events: List[Dict[str, Any]] = []
    for key, group in buckets.items():
        proposal_id = f"prop-{hashlib.sha256(key.encode('utf-8')).hexdigest()[:12]}"
        sources = sorted({str(g.get("source")) for g in group})
        source_line_ids = [str(g.get("line_id")) for g in group]
        doses = {str(g.get("dose_text") or "").strip().lower() for g in group if g.get("dose_text")}
        display = str(group[0].get("normalized_display") or group[0].get("display_name") or key)
        merged.append(
            {
                "proposal_id": proposal_id,
                "merge_key": key,
                "display_name": display,
                "rxcui": group[0].get("rxcui"),
                "is_supplement": bool(group[0].get("is_supplement")) or key.startswith("supp:"),
                "ingredients": group[0].get("ingredients") or [],
                "sources": sources,
                "source_line_ids": source_line_ids,
                "contributing_lines": group,
                "dose_texts": sorted(doses),
                "status_flags": sorted({str(g.get("status") or "") for g in group}),
            }
        )
        if len(group) > 1:
            merge_events.append(
                {
                    "merge_key": key,
                    "proposal_id": proposal_id,
                    "merged_count": len(group),
                    "sources": sources,
                    "source_line_ids": source_line_ids,
                }
            )
    return merged, merge_events
