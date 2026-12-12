"""Incident lifecycle — open, classify, clocks, notifications, report draft."""

from __future__ import annotations

from datetime import datetime, timezone
from functools import lru_cache
from typing import Callable, Optional
from uuid import uuid4

from src.medical.incidents.clocks import build_clocks_and_tasks
from src.medical.incidents.models import (
    IncidentSeverity,
    OpenIncidentRequest,
    SecurityIncident,
)
from src.medical.incidents.store import IncidentStore
from src.medical.platform_hooks import append_audit, schedule_notification
from src.medical.security_events.emitter import emit_security_event
from src.medical.security_events.models import (
    EmitSecurityEventRequest,
    SecurityOutcome,
    SecuritySeverity,
)

ClockFn = Callable[[], datetime]


def _utc_now_iso(now_fn: ClockFn) -> str:
    return now_fn().isoformat()


class IncidentService:
    def __init__(
        self,
        store: Optional[IncidentStore] = None,
        now_fn: Optional[ClockFn] = None,
    ) -> None:
        self._store = store or IncidentStore()
        self._now_fn = now_fn or (lambda: datetime.now(timezone.utc))

    def open_incident(self, request: OpenIncidentRequest) -> SecurityIncident:
        discovered = request.discovered_at
        if discovered:
            discovered_dt = datetime.fromisoformat(discovered.replace("Z", "+00:00"))
        else:
            discovered_dt = self._now_fn()
        clocks, tasks = build_clocks_and_tasks(
            discovered_at=discovered_dt,
            severity=request.severity,
            regime_ids=request.regime_ids,
            now_fn=self._now_fn,
        )
        incident_id = f"inc-{uuid4().hex[:12]}"
        opened_at = _utc_now_iso(self._now_fn)
        incident = SecurityIncident(
            incident_id=incident_id,
            title=request.title,
            severity=request.severity,
            classification=request.classification,
            source_event_seq=request.source_event_seq,
            opened_at=opened_at,
            discovered_at=discovered_dt.isoformat(),
            tenant_id=request.tenant_id,
            clocks=clocks,
            tasks=tasks,
            report_draft=(
                "DRAFT — clinician review required: security incident packet for "
                f"{request.title} (severity={request.severity.value})."
            ),
        )
        self._store.save(incident)
        for task in tasks:
            schedule_notification(
                tenant_id=request.tenant_id,
                recipient_ref="security-operations",
                template_key="incidents.reporting_clock_due",
                locale="en",
                fire_at=task.due_at,
                payload={"incident_id": incident_id, "task": task.title},
                domain="incidents",
                metadata={"task_id": task.task_id},
                critical=request.severity in {IncidentSeverity.HIGH, IncidentSeverity.CRITICAL},
            )
        append_audit(
            "incidents",
            "incident_opened",
            {"incident_id": incident_id, "severity": request.severity.value},
        )
        emit_security_event(
            EmitSecurityEventRequest(
                category="incident",
                event_class="security_incident",
                activity="incident_opened",
                source_module="incidents",
                tenant_id=request.tenant_id,
                outcome=SecurityOutcome.SUCCESS,
                severity=SecuritySeverity(request.severity.value),
                metadata={"incident_id": incident_id, "clock_count": len(clocks)},
            )
        )
        return incident

    def get(self, incident_id: str) -> Optional[SecurityIncident]:
        return self._store.get(incident_id)

    def open_from_event_seq(
        self,
        event_seq: int,
        *,
        title: str,
        severity: IncidentSeverity = IncidentSeverity.HIGH,
    ) -> SecurityIncident:
        return self.open_incident(
            OpenIncidentRequest(
                title=title,
                severity=severity,
                source_event_seq=event_seq,
            )
        )


@lru_cache(maxsize=1)
def get_incident_service() -> IncidentService:
    return IncidentService()
