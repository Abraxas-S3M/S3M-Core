"""Compute policy field deltas for operator preview."""

from __future__ import annotations

from typing import Any, Dict, List, Tuple


def _flatten(prefix: str, value: Any, out: Dict[str, Any]) -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            _flatten(f"{prefix}.{key}" if prefix else str(key), child, out)
        return
    if isinstance(value, list):
        out[prefix] = value
        return
    out[prefix] = value


def flatten_mapping(data: Dict[str, Any]) -> Dict[str, Any]:
    flat: Dict[str, Any] = {}
    _flatten("", data, flat)
    return flat


def diff_policy_mappings(
    before: Dict[str, Any],
    after: Dict[str, Any],
) -> Dict[str, Any]:
    """Return structured deltas for queues, due windows, mappings, grants, and destinations."""
    b = flatten_mapping(before)
    a = flatten_mapping(after)
    keys = sorted(set(b) | set(a))
    changed_fields: List[Dict[str, Any]] = []
    for key in keys:
        if b.get(key) != a.get(key):
            changed_fields.append({"field": key, "before": b.get(key), "after": a.get(key)})

    categories = {
        "due_windows": [],
        "queues": [],
        "mappings": [],
        "grants": [],
        "destination_fields": [],
        "other": [],
    }
    for row in changed_fields:
        field = row["field"]
        if "due" in field or "timing.default_due" in field:
            categories["due_windows"].append(row)
        elif "queue" in field:
            categories["queues"].append(row)
        elif "mapping" in field or "concept" in field or "variant" in field:
            categories["mappings"].append(row)
        elif "grant" in field or "authorized" in field or "recipient" in field:
            categories["grants"].append(row)
        elif "destination" in field or "export" in field or "suppress" in field:
            categories["destination_fields"].append(row)
        else:
            categories["other"].append(row)

    return {
        "changed_field_count": len(changed_fields),
        "changed_fields": changed_fields,
        "by_category": categories,
    }


def coverage_suppression_delta(before: Dict[str, Any], after: Dict[str, Any]) -> Tuple[int, int]:
    return int(before.get("suppression_threshold", 0)), int(after.get("suppression_threshold", 0))