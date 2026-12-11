"""Waitlist ordering — FIFO by position with requirement-aware auto-offer on cancellation."""

from __future__ import annotations

from typing import List, Optional

from src.medical.scheduling.booking_rules import slot_matches_requirements
from src.medical.scheduling.models import WaitlistEntry, WaitlistStatus


def sort_waitlist(entries: List[WaitlistEntry]) -> List[WaitlistEntry]:
    return sorted(entries, key=lambda e: (e.position, e.created_at))


def next_waitlist_offer(
    entries: List[WaitlistEntry],
    *,
    schedule_id: str,
    slot,
) -> Optional[WaitlistEntry]:
    """Pick the earliest active entry on this schedule that matches the freed slot."""
    candidates = sort_waitlist(
        [
            e
            for e in entries
            if e.schedule_id == schedule_id and e.status == WaitlistStatus.ACTIVE
        ]
    )
    for entry in candidates:
        if slot_matches_requirements(slot, entry.requirements):
            return entry
    return None
