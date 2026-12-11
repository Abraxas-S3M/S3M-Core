"""Unit readiness aggregates with k-anonymity and small-cell suppression (MX-27)."""

from __future__ import annotations

from typing import Iterable, List, Optional, Sequence

from src.medical.military.models import (
    K_ANONYMITY_MIN,
    MemberReadinessRow,
    ReadinessBucketCounts,
    UnitReadinessAggregate,
)


def suppress_small_cell(value: int, *, k: int = K_ANONYMITY_MIN) -> Optional[int]:
    """Hide bucket counts that could re-identify individuals in small units."""
    if value <= 0:
        return 0
    if value < k:
        return None
    return value


def aggregate_unit_readiness(
    unit_id: str,
    members: Sequence[MemberReadinessRow],
    *,
    k: int = K_ANONYMITY_MIN,
) -> UnitReadinessAggregate:
    """Roll up member rows into commander-safe counts; diagnoses never enter this path."""
    headcount = len(members)
    if headcount < k:
        return UnitReadinessAggregate(
            unit_id=unit_id,
            headcount=headcount,
            k_anonymity_min=k,
            k_anonymity_met=False,
            counts=ReadinessBucketCounts(),
            suppressed_reason=f"unit_headcount_below_k:{headcount}<{k}",
        )

    totals = {
        "overdue_screenings": sum(m.overdue_screenings for m in members),
        "profile_limited": sum(m.profile_limited for m in members),
        "immunization_overdue": sum(m.immunization_overdue for m in members),
        "dental_overdue": sum(m.dental_overdue for m in members),
    }
    counts = ReadinessBucketCounts(
        overdue_screenings=suppress_small_cell(totals["overdue_screenings"], k=k),
        profile_limited=suppress_small_cell(totals["profile_limited"], k=k),
        immunization_overdue=suppress_small_cell(totals["immunization_overdue"], k=k),
        dental_overdue=suppress_small_cell(totals["dental_overdue"], k=k),
    )
    return UnitReadinessAggregate(
        unit_id=unit_id,
        headcount=headcount,
        k_anonymity_min=k,
        k_anonymity_met=True,
        counts=counts,
    )


def collect_diagnosis_leaks(payload: object) -> List[str]:
    """Test helper — detect diagnosis tokens that must not appear in commander payloads."""
    text = str(payload).lower()
    forbidden = ("icd-", "diagnosis", "condition_id", "display")
    leaked = [token for token in forbidden if token in text]
    return leaked


def member_rows_from_iterable(rows: Iterable[MemberReadinessRow]) -> List[MemberReadinessRow]:
    return list(rows)
