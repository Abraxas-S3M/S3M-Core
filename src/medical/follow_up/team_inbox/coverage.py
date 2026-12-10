"""Resolve covering reviewer from versioned schedule — local timezone and holidays."""

from __future__ import annotations

from datetime import date, datetime, time
from typing import Any, Dict, Optional
from zoneinfo import ZoneInfo

from src.medical.follow_up.team_inbox.policy import CoverageSchedule, DepartmentInboxPolicy


def active_schedule(policy: DepartmentInboxPolicy, at: datetime) -> Optional[CoverageSchedule]:
    """Pick the latest schedule version effective at ``at`` (compared in UTC)."""
    if at.tzinfo is None:
        at = at.replace(tzinfo=ZoneInfo("UTC"))
    chosen: Optional[CoverageSchedule] = None
    for sched in policy.coverage_schedules:
        eff = datetime.fromisoformat(sched.effective_from)
        if eff.tzinfo is None:
            eff = eff.replace(tzinfo=ZoneInfo("UTC"))
        if at >= eff and (chosen is None or sched.schedule_version > chosen.schedule_version):
            chosen = sched
    return chosen


def _parse_local_instant(schedule: CoverageSchedule, local_iso: str) -> datetime:
    tz = ZoneInfo(schedule.timezone)
    dt = datetime.fromisoformat(local_iso)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=tz)
    return dt.astimezone(tz)


def _is_holiday(schedule: CoverageSchedule, local_day: date) -> bool:
    day_str = local_day.isoformat()
    return day_str in schedule.holidays


def _actor_unavailable(schedule: CoverageSchedule, actor_id: str, local_dt: datetime) -> bool:
    for block in schedule.unavailable_periods:
        if str(block.get("actor_id")) != actor_id:
            continue
        start = _parse_local_instant(schedule, str(block["start_local"]))
        end = _parse_local_instant(schedule, str(block["end_local"]))
        if start <= local_dt < end:
            return True
    return False


def _shift_covers(schedule: CoverageSchedule, shift_actor: str, local_dt: datetime) -> bool:
    if _is_holiday(schedule, local_dt.date()):
        return False
    if _actor_unavailable(schedule, shift_actor, local_dt):
        return False
    dow = local_dt.weekday()
    local_t = local_dt.time()
    for shift in schedule.shifts:
        if shift.actor_id != shift_actor:
            continue
        if dow not in shift.days_of_week:
            continue
        start = time.fromisoformat(shift.start_local)
        end = time.fromisoformat(shift.end_local)
        if start <= local_t < end:
            return True
    return False


def resolve_covering_actor(
    policy: DepartmentInboxPolicy,
    *,
    at: datetime,
) -> Dict[str, Any]:
    """Return covering actor id and audit metadata; accountable owner unchanged elsewhere."""
    schedule = active_schedule(policy, at)
    if schedule is None:
        return {
            "covering_actor_id": policy.primary_reviewer_actor_id,
            "schedule_version": None,
            "resolution": "no_schedule_primary_reviewer",
            "fallback_actor_id": None,
            "timezone": None,
        }

    tz = ZoneInfo(schedule.timezone)
    if at.tzinfo is None:
        local_dt = at.replace(tzinfo=ZoneInfo("UTC")).astimezone(tz)
    else:
        local_dt = at.astimezone(tz)

    for shift in schedule.shifts:
        if _shift_covers(schedule, shift.actor_id, local_dt):
            return {
                "covering_actor_id": shift.actor_id,
                "schedule_version": schedule.schedule_version,
                "resolution": "shift_match",
                "fallback_actor_id": schedule.fallback_actor_id,
                "timezone": schedule.timezone,
            }

    return {
        "covering_actor_id": schedule.fallback_actor_id,
        "schedule_version": schedule.schedule_version,
        "resolution": "fallback_named",
        "fallback_actor_id": schedule.fallback_actor_id,
        "timezone": schedule.timezone,
    }
