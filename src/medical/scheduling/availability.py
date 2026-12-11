"""Expand care-team availability templates into bookable Slot rows (timezone-aware)."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Iterable, List
from uuid import uuid4
from zoneinfo import ZoneInfo

from src.medical.scheduling.models import (
    AvailabilityTemplate,
    SlotRecord,
    SlotStatus,
)


def _parse_local_hm(value: str) -> time:
    parts = value.strip().split(":")
    if len(parts) != 2:
        raise ValueError(f"invalid_local_time:{value}")
    hour, minute = int(parts[0]), int(parts[1])
    return time(hour=hour, minute=minute)


def _local_to_utc_iso(local_dt: datetime) -> str:
    if local_dt.tzinfo is None:
        raise ValueError("timezone_required")
    return local_dt.astimezone(ZoneInfo("UTC")).isoformat()


def iter_slots_for_template(
    template: AvailabilityTemplate,
    *,
    range_start: date,
    range_end: date,
) -> Iterable[SlotRecord]:
    """Materialize FHIR Slot candidates for each weekly block within [range_start, range_end]."""
    tz = ZoneInfo(template.timezone)
    duration = timedelta(minutes=template.slot_duration_minutes)
    valid_from = date.fromisoformat(template.valid_from[:10])
    valid_until = (
        date.fromisoformat(template.valid_until[:10]) if template.valid_until else range_end
    )
    start_day = max(range_start, valid_from)
    end_day = min(range_end, valid_until)
    blocks_by_dow = {b.day_of_week: b for b in template.weekly_blocks}
    day = start_day
    while day <= end_day:
        block = blocks_by_dow.get(day.weekday())
        if block is not None:
            block_start = _parse_local_hm(block.start_local)
            block_end = _parse_local_hm(block.end_local)
            cursor = datetime.combine(day, block_start, tzinfo=tz)
            boundary = datetime.combine(day, block_end, tzinfo=tz)
            while cursor + duration <= boundary:
                slot_end = cursor + duration
                yield SlotRecord(
                    slot_id=f"slot-{uuid4().hex[:12]}",
                    schedule_id=template.schedule_id,
                    status=SlotStatus.FREE,
                    start=_local_to_utc_iso(cursor),
                    end=_local_to_utc_iso(slot_end),
                    timezone=template.timezone,
                    visit_types=list(template.visit_types),
                    modalities=list(template.modalities),
                    languages=list(template.languages),
                    interpreter_available=template.interpreter_available,
                )
                cursor = slot_end
        day += timedelta(days=1)


def slots_for_range(
    templates: List[AvailabilityTemplate],
    *,
    range_start: date,
    range_end: date,
) -> List[SlotRecord]:
    out: List[SlotRecord] = []
    for tpl in templates:
        out.extend(iter_slots_for_template(tpl, range_start=range_start, range_end=range_end))
    out.sort(key=lambda s: s.start)
    return out
