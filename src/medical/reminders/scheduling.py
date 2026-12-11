"""RRULE expansion, quiet-hours shifting, and patient routine-window adjustments."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import List, Optional, Sequence, Tuple
from zoneinfo import ZoneInfo

from dateutil import parser as date_parser
from dateutil.rrule import rrulestr

from src.medical.reminders.models import RoutineWindowPreference


def _parse_local_time(hhmm: str) -> time:
    parts = (hhmm or "00:00").strip().split(":")
    hour = int(parts[0])
    minute = int(parts[1]) if len(parts) > 1 else 0
    return time(hour=hour, minute=minute)


def _localize(dt: datetime, tz_name: str) -> datetime:
    tz = ZoneInfo(tz_name)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=tz)
    return dt.astimezone(tz)


def expand_rule_occurrences(
    *,
    rrule: Optional[str],
    fire_at: Optional[str],
    timezone: str,
    range_start: datetime,
    range_end: datetime,
) -> List[datetime]:
    """Expand an RRULE or single fire_at into timezone-aware instants inside ``range``."""
    start = _localize(range_start, timezone)
    end = _localize(range_end, timezone)
    if fire_at:
        instant = date_parser.isoparse(fire_at)
        instant = _localize(instant, timezone)
        if start <= instant <= end:
            return [instant]
        return []
    if not rrule:
        return []
    text = rrule if rrule.upper().startswith("RRULE:") else f"RRULE:{rrule}"
    rule = rrulestr(text, dtstart=start, ignoretz=False)
    return [ _localize(dt, timezone) for dt in rule.between(start, end, inc=True) ]


def shift_for_quiet_hours(
    instant: datetime,
    quiet_hours: Optional[Tuple[str, str]],
    tz_name: str,
) -> datetime:
    """Move instants that fall inside quiet hours to the end of the quiet window (local)."""
    if not quiet_hours:
        return instant
    tz = ZoneInfo(tz_name)
    local = instant.astimezone(tz)
    start_t = _parse_local_time(quiet_hours[0])
    end_t = _parse_local_time(quiet_hours[1])
    local_time = local.timetz().replace(tzinfo=None)
    in_quiet = False
    if start_t < end_t:
        in_quiet = start_t <= local_time < end_t
    else:
        # Overnight quiet hours (e.g. 22:00–07:00)
        in_quiet = local_time >= start_t or local_time < end_t
    if not in_quiet:
        return instant
    target_date = local.date()
    if start_t >= end_t and local_time >= start_t:
        target_date = target_date + timedelta(days=1)
    shifted_local = datetime.combine(target_date, end_t, tzinfo=tz)
    return shifted_local.astimezone(instant.tzinfo or tz)


def shift_for_routine_windows(
    instant: datetime,
    preferences: Sequence[RoutineWindowPreference],
    tz_name: str,
) -> datetime:
    """Apply patient-stored routine windows (prayer, fasting, etc.) — never inferred."""
    if not preferences:
        return instant
    tz = ZoneInfo(tz_name)
    current = instant
    for pref in preferences:
        if pref.timezone:
            tz = ZoneInfo(pref.timezone)
        local = current.astimezone(tz)
        start_t = _parse_local_time(pref.window_start)
        end_t = _parse_local_time(pref.window_end)
        local_time = local.timetz().replace(tzinfo=None)
        inside = False
        if start_t < end_t:
            inside = start_t <= local_time < end_t
        else:
            inside = local_time >= start_t or local_time < end_t
        if not inside:
            continue
        if pref.shift_policy == "skip_if_inside":
            # Move to just after window ends on the same local day (or next day if overnight).
            target_date: date = local.date()
            if start_t >= end_t and local_time >= start_t:
                target_date = target_date + timedelta(days=1)
            current = datetime.combine(target_date, end_t, tzinfo=tz).astimezone(current.tzinfo or tz)
        else:
            target_date = local.date()
            if start_t >= end_t and local_time >= start_t:
                target_date = target_date + timedelta(days=1)
            current = datetime.combine(target_date, end_t, tzinfo=tz).astimezone(current.tzinfo or tz)
    return current


def effective_fire_time(
    nominal: datetime,
    *,
    timezone: str,
    quiet_hours: Optional[Tuple[str, str]],
    routine_prefs: Sequence[RoutineWindowPreference],
) -> datetime:
    after_quiet = shift_for_quiet_hours(nominal, quiet_hours, timezone)
    return shift_for_routine_windows(after_quiet, routine_prefs, timezone)
