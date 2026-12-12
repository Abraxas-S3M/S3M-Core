"""Incident models — classification, clocks, tasks, report draft."""

from __future__ import annotations

from enum import Enum
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class IncidentStatus(str, Enum):
    OPEN = "open"
    CONTAINED = "contained"
    CLOSED = "closed"


class IncidentSeverity(str, Enum):
    INFORMATIONAL = "informational"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class ReportingClockStatus(str, Enum):
    PENDING = "pending"
    DUE = "due"
    COMPLETE = "complete"
    MISSED = "missed"


class ReportingClock(BaseModel):
    clock_id: str
    regime_id: str
    label: str
    due_at: str
    status: ReportingClockStatus = ReportingClockStatus.PENDING
    completed_at: Optional[str] = None


class IncidentTask(BaseModel):
    task_id: str
    title: str
    due_at: str
    status: str = "open"
    notification_ref: Optional[str] = None


class SecurityIncident(BaseModel):
    incident_id: str
    title: str
    status: IncidentStatus = IncidentStatus.OPEN
    severity: IncidentSeverity = IncidentSeverity.MEDIUM
    classification: str = ""
    source_event_seq: Optional[int] = None
    opened_at: str
    discovered_at: str
    tenant_id: str = "synthetic-tenant"
    clocks: List[ReportingClock] = Field(default_factory=list)
    tasks: List[IncidentTask] = Field(default_factory=list)
    report_draft: str = Field(
        default="DRAFT — clinician review required: incident report for security officer review."
    )
    metadata: Dict[str, Any] = Field(default_factory=dict)


class OpenIncidentRequest(BaseModel):
    title: str = Field(min_length=3, max_length=256)
    severity: IncidentSeverity = IncidentSeverity.MEDIUM
    classification: str = Field(default="", max_length=128)
    source_event_seq: Optional[int] = None
    tenant_id: str = "synthetic-tenant"
    regime_ids: Optional[List[str]] = None
    discovered_at: Optional[str] = None
