"""Reporting clock projection from incident regimes."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Callable, List, Optional
from uuid import uuid4

from src.medical.incidents.models import (
    IncidentSeverity,
    IncidentTask,
    ReportingClock,
    ReportingClockStatus,
)
from src.medical.incidents.regimes import IncidentRegime, load_incident_regimes

ClockFn = Callable[[], datetime]


def _default_now() -> datetime:
    return datetime.now(timezone.utc)


def build_clocks_and_tasks(
    *,
    discovered_at: datetime,
    severity: IncidentSeverity,
    regime_ids: Optional[List[str]],
    now_fn: ClockFn = _default_now,
) -> tuple[List[ReportingClock], List[IncidentTask]]:
    regimes = load_incident_regimes()
    selected = regime_ids or list(regimes.keys())
    clocks: List[ReportingClock] = []
    tasks: List[IncidentTask] = []
    sev = severity.value
    for regime_id in selected:
        regime: Optional[IncidentRegime] = regimes.get(regime_id)
        if regime is None:
            continue
        for clock_def in regime.clocks:
            if sev not in clock_def.severity_classes:
                continue
            due = discovered_at + timedelta(hours=clock_def.max_hours_after_discovery)
            due_at = due.isoformat()
            status = ReportingClockStatus.PENDING
            if now_fn() >= due:
                status = ReportingClockStatus.DUE
            clocks.append(
                ReportingClock(
                    clock_id=clock_def.clock_id,
                    regime_id=regime_id,
                    label=clock_def.label,
                    due_at=due_at,
                    status=status,
                )
            )
            task_id = f"task-{uuid4().hex[:10]}"
            tasks.append(
                IncidentTask(
                    task_id=task_id,
                    title=f"{regime.display_name}: {clock_def.label}",
                    due_at=due_at,
                    notification_ref=f"notif-{task_id}",
                )
            )
    return clocks, tasks
