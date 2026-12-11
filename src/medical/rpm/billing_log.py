"""RPM billing documentation counters — reading days and management minutes (no claims)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Optional, Sequence, Set

from src.medical.rpm.config import RpmBillingRulesDocument, get_rpm_billing_rules


def _parse_effective_day(ts: str) -> date:
    normalized = ts.replace("Z", "+00:00")
    dt = datetime.fromisoformat(normalized)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).date()


def _month_key(d: date) -> str:
    return f"{d.year:04d}-{d.month:02d}"


def _rolling_window_start(end: date, period_days: int) -> date:
    return end - timedelta(days=period_days - 1)


@dataclass(frozen=True)
class BillingPeriodSummary:
    patient_id: str
    period_label: str
    reading_days: int
    management_minutes: int
    code_flags: Dict[str, bool]
    code_notes: Dict[str, str]
    draft_label: str = "DRAFT — clinician review required"


def count_reading_days(effective_timestamps: Sequence[str]) -> int:
    unique: Set[date] = set()
    for ts in effective_timestamps:
        try:
            unique.add(_parse_effective_day(ts))
        except ValueError:
            continue
    return len(unique)


def reading_days_in_window(effective_timestamps: Sequence[str], *, window_end: date, period_days: int) -> int:
    start = _rolling_window_start(window_end, period_days)
    days: Set[date] = set()
    for ts in effective_timestamps:
        try:
            day = _parse_effective_day(ts)
        except ValueError:
            continue
        if start <= day <= window_end:
            days.add(day)
    return len(days)


def evaluate_code_flags(
    *,
    rules: RpmBillingRulesDocument,
    reading_days_30: int,
    reading_days_month: int,
    management_minutes_month: int,
    as_of: date,
) -> tuple[Dict[str, bool], Dict[str, str]]:
    flags: Dict[str, bool] = {}
    notes: Dict[str, str] = {}
    for code, rule in rules.codes.items():
        eff = rule.params.get("effective_from")
        if eff:
            eff_day = _parse_effective_day(str(eff))
            if as_of < eff_day:
                flags[code] = False
                notes[code] = f"not effective until {eff_day.isoformat()}"
                continue
        kind = rule.kind
        if kind == "setup_once_per_episode":
            flags[code] = False
            notes[code] = "requires episode setup marker (not auto-flagged)"
        elif kind == "reading_days":
            min_days = int(rule.params.get("min_reading_days", 16))
            flags[code] = reading_days_30 >= min_days
            notes[code] = f"{reading_days_30} reading days in 30-day window (need {min_days}+)"
        elif kind == "reading_days_short":
            lo = int(rule.params.get("min_reading_days", 2))
            hi = int(rule.params.get("max_reading_days", 15))
            flags[code] = lo <= reading_days_30 <= hi
            notes[code] = f"{reading_days_30} days (eligible {lo}–{hi})"
        elif kind == "management_minutes":
            min_m = int(rule.params.get("min_minutes", 20))
            flags[code] = management_minutes_month >= min_m
            notes[code] = f"{management_minutes_month} min in calendar month (need {min_m}+)"
        elif kind == "management_minutes_short":
            lo = int(rule.params.get("min_minutes", 10))
            hi = int(rule.params.get("max_minutes", 19))
            flags[code] = lo <= management_minutes_month <= hi
            notes[code] = f"{management_minutes_month} min (eligible {lo}–{hi})"
        elif kind == "management_minutes_increment":
            block = int(rule.params.get("minute_block", 20))
            req = str(rule.params.get("requires_code") or "")
            base = flags.get(req, False)
            extra_blocks = max(0, (management_minutes_month - 20) // block) if base else 0
            flags[code] = extra_blocks >= 1
            notes[code] = f"additional {block}-min blocks after 99457: {extra_blocks}"
        else:
            flags[code] = False
            notes[code] = "unknown rule kind"
    return flags, notes


def summarize_patient_period(
    *,
    patient_id: str,
    effective_timestamps: Sequence[str],
    management_minutes_by_month: Dict[str, int],
    as_of: Optional[date] = None,
    rules: Optional[RpmBillingRulesDocument] = None,
) -> List[BillingPeriodSummary]:
    """Return calendar-month summaries plus a rolling 30-day window anchored at ``as_of``."""
    doc = rules or get_rpm_billing_rules()
    today = as_of or datetime.now(timezone.utc).date()
    rolling_30 = reading_days_in_window(effective_timestamps, window_end=today, period_days=30)

    by_month: Dict[str, List[str]] = {}
    for ts in effective_timestamps:
        try:
            mk = _month_key(_parse_effective_day(ts))
        except ValueError:
            continue
        by_month.setdefault(mk, []).append(ts)

    months = sorted(set(by_month.keys()) | set(management_minutes_by_month.keys()))
    summaries: List[BillingPeriodSummary] = []
    for mk in months:
        rd_month = count_reading_days(by_month.get(mk, []))
        mm = int(management_minutes_by_month.get(mk, 0))
        year_s, mon_s = mk.split("-", 1)
        month_end = date(int(year_s), int(mon_s), 28)
        while True:
            try:
                month_end = date(int(year_s), int(mon_s), month_end.day + 1)
            except ValueError:
                break
        month_end = month_end - timedelta(days=1)
        flags, notes = evaluate_code_flags(
            rules=doc,
            reading_days_30=rolling_30 if mk == _month_key(today) else rd_month,
            reading_days_month=rd_month,
            management_minutes_month=mm,
            as_of=month_end,
        )
        summaries.append(
            BillingPeriodSummary(
                patient_id=patient_id,
                period_label=mk,
                reading_days=rd_month,
                management_minutes=mm,
                code_flags=flags,
                code_notes=notes,
            )
        )
    if not summaries:
        flags, notes = evaluate_code_flags(
            rules=doc,
            reading_days_30=rolling_30,
            reading_days_month=0,
            management_minutes_month=0,
            as_of=today,
        )
        summaries.append(
            BillingPeriodSummary(
                patient_id=patient_id,
                period_label=_month_key(today),
                reading_days=0,
                management_minutes=0,
                code_flags=flags,
                code_notes=notes,
            )
        )
    return summaries
