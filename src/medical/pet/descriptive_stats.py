"""Deterministic descriptive statistics for PET personal baselines — no inference."""

from __future__ import annotations

from decimal import Decimal
from statistics import median
from typing import Any, Dict, List, Sequence, Tuple


def _sorted_decimals(values: Sequence[Decimal]) -> List[Decimal]:
    return sorted(values, key=lambda v: (v, str(v)))


def quartiles(values: Sequence[Decimal]) -> Tuple[Decimal, Decimal, Decimal]:
    """Return (q1, median, q3) with deterministic interpolation for even counts."""
    ordered = _sorted_decimals(values)
    n = len(ordered)
    if n == 0:
        raise ValueError("empty_series")
    if n == 1:
        v = ordered[0]
        return v, v, v

    def _percentile(p: float) -> Decimal:
        if n == 1:
            return ordered[0]
        rank = p * (n - 1)
        lo = int(rank)
        hi = min(lo + 1, n - 1)
        frac = Decimal(str(rank - lo))
        return ordered[lo] + (ordered[hi] - ordered[lo]) * frac

    med = Decimal(str(median([float(v) for v in ordered])))
    q1 = _percentile(0.25)
    q3 = _percentile(0.75)
    return q1, med, q3


def recent_change(values_by_time: Sequence[Tuple[str, Decimal]]) -> Dict[str, Any]:
    """Delta between the last two points in effective-time order."""
    if len(values_by_time) < 2:
        return {"available": False, "reason": "insufficient_points"}
    ordered = sorted(values_by_time, key=lambda row: row[0])
    prev_t, prev_v = ordered[-2]
    last_t, last_v = ordered[-1]
    delta = last_v - prev_v
    return {
        "available": True,
        "previous_effective_at": prev_t,
        "last_effective_at": last_t,
        "previous_value": str(prev_v),
        "last_value": str(last_v),
        "delta": str(delta),
    }


def gap_intervals(effective_times: Sequence[str]) -> List[Dict[str, str]]:
    ordered = sorted(effective_times)
    gaps: List[Dict[str, str]] = []
    for idx in range(len(ordered) - 1):
        gaps.append({"from_effective_at": ordered[idx], "to_effective_at": ordered[idx + 1]})
    return gaps


def compute_descriptive_stats(
  values_by_time: Sequence[Tuple[str, Decimal]],
) -> Dict[str, Any]:
    values = [v for _, v in values_by_time]
    q1, med, q3 = quartiles(values)
    iqr = q3 - q1
    return {
        "observation_count": len(values),
        "median": str(med),
        "q1": str(q1),
        "q3": str(q3),
        "iqr": str(iqr),
        "recent_change": recent_change(values_by_time),
        "value_span": {
            "min": str(min(values)),
            "max": str(max(values)),
        },
    }