"""Aggregate disclosure control — suppress cohort cells below k (default 11)."""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Tuple

DEFAULT_K = 11


def cell_key(row: Mapping[str, Any], *, dimensions: Tuple[str, ...]) -> str:
    parts = [str(row.get(dim, "")) for dim in dimensions]
    return "|".join(parts)


def apply_k_anonymity(
    rows: List[Mapping[str, Any]],
    *,
    count_field: str = "count",
    k: int = DEFAULT_K,
    dimensions: Tuple[str, ...] = ("unit", "condition"),
) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Return redacted rows and keys of suppressed cells.

    Mission context: commander-facing aggregates must not expose very small units.
    """
    if k < 1:
        raise ValueError("k must be positive")
    published: List[Dict[str, Any]] = []
    suppressed: List[str] = []
    for row in rows:
        key = cell_key(row, dimensions=dimensions)
        count = int(row.get(count_field) or 0)
        if count < k:
            suppressed.append(key)
            published.append(
                {
                    **dict(row),
                    count_field: None,
                    "suppressed": True,
                    "suppression_reason": f"count<{k}",
                }
            )
        else:
            published.append({**dict(row), "suppressed": False})
    return published, suppressed
