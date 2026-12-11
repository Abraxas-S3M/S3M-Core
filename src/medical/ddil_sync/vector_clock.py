"""Per-record vector clocks for DDIL partition-tolerant merge (MX-29).

Tactical note: forward operating bases may diverge for hours; clocks detect
concurrent edits without trusting wall clock alone across disconnected nodes.
"""

from __future__ import annotations

from enum import Enum
from typing import Dict, Mapping


class ClockRelation(str, Enum):
    BEFORE = "before"
    AFTER = "after"
    EQUAL = "equal"
    CONCURRENT = "concurrent"


def increment(clock: Dict[str, int], node_id: str) -> Dict[str, int]:
    out = dict(clock)
    out[node_id] = out.get(node_id, 0) + 1
    return out


def merge(a: Mapping[str, int], b: Mapping[str, int]) -> Dict[str, int]:
    keys = set(a.keys()) | set(b.keys())
    return {k: max(int(a.get(k, 0)), int(b.get(k, 0))) for k in keys}


def compare(a: Mapping[str, int], b: Mapping[str, int]) -> ClockRelation:
    keys = set(a.keys()) | set(b.keys())
    a_le_b = True
    b_le_a = True
    for key in keys:
        av = int(a.get(key, 0))
        bv = int(b.get(key, 0))
        if av > bv:
            a_le_b = False
        if bv > av:
            b_le_a = False
    if a_le_b and b_le_a:
        return ClockRelation.EQUAL
    if a_le_b and not b_le_a:
        return ClockRelation.BEFORE
    if b_le_a and not a_le_b:
        return ClockRelation.AFTER
    return ClockRelation.CONCURRENT
