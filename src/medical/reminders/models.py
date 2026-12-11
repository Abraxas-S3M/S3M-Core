"""Reminder rules, instances, templates, and patient routine preferences (synthetic MEDX)."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, Optional, Sequence, Tuple


class ReminderChannel(str, Enum):
    IN_APP = "in_app"
    EMAIL = "email"
    SMS = "sms"
    PUSH = "push"


class ReminderKind(str, Enum):
    MEDICATION = "medication"
    READING = "reading"
    APPOINTMENT = "appointment"
    SCREENING = "screening"
    FOLLOW_UP = "follow_up"


class InstanceStatus(str, Enum):
    PENDING = "pending"
    DELIVERED = "delivered"
    MISSED = "missed"
    ESCALATED = "escalated"
    CANCELLED = "cancelled"


class TemplateApprovalStatus(str, Enum):
    DRAFT = "draft"
    APPROVED = "approved"
    RETIRED = "retired"


@dataclass
class ReminderTemplateVersion:
    """Clinician-approved reminder copy — only APPROVED versions may be rendered."""

    template_version_id: str
    template_key: str
    version: int
    language: str
    body: str
    status: TemplateApprovalStatus
    approver_id: str
    approved_at: Optional[str]
    intended_use: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "template_version_id": self.template_version_id,
            "template_key": self.template_key,
            "version": self.version,
            "language": self.language,
            "body": self.body,
            "status": self.status.value,
            "approver_id": self.approver_id,
            "approved_at": self.approved_at,
            "intended_use": self.intended_use,
        }


@dataclass
class RoutineWindowPreference:
    """Patient-declared routine window — never inferred; shifts fire times only when configured."""

    preference_id: str
    patient_id: str
    label: str
    timezone: str
    # ISO local times HH:MM applied daily in ``timezone``
    window_start: str
    window_end: str
    shift_policy: str  # "defer_until_after" | "skip_if_inside"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "preference_id": self.preference_id,
            "patient_id": self.patient_id,
            "label": self.label,
            "timezone": self.timezone,
            "window_start": self.window_start,
            "window_end": self.window_end,
            "shift_policy": self.shift_policy,
        }


@dataclass
class ReminderRule:
    rule_id: str
    patient_id: str
    reminder_kind: ReminderKind
    rrule: Optional[str]
    fire_at: Optional[str]
    timezone: str
    channels: Tuple[str, ...]
    quiet_hours: Optional[Tuple[str, str]]
    language: str
    template_key: str
    template_version_id: str
    linked_resource: Dict[str, str]
    critical: bool
    escalation_team_id: Optional[str]
    metadata: Dict[str, Any] = field(default_factory=dict)
    max_patient_retries: int = 2

    def to_dict(self) -> Dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "patient_id": self.patient_id,
            "reminder_kind": self.reminder_kind.value,
            "rrule": self.rrule,
            "fire_at": self.fire_at,
            "timezone": self.timezone,
            "channels": list(self.channels),
            "quiet_hours": list(self.quiet_hours) if self.quiet_hours else None,
            "language": self.language,
            "template_key": self.template_key,
            "template_version_id": self.template_version_id,
            "linked_resource": dict(self.linked_resource),
            "critical": self.critical,
            "escalation_team_id": self.escalation_team_id,
            "metadata": dict(self.metadata),
            "max_patient_retries": self.max_patient_retries,
        }


@dataclass
class ReminderInstance:
    instance_id: str
    rule_id: str
    patient_id: str
    nominal_scheduled_at: str
    effective_scheduled_at: str
    status: InstanceStatus
    retry_count: int = 0
    last_attempt_at: Optional[str] = None
    delivery_channel: Optional[str] = None
    escalation_task_id: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "instance_id": self.instance_id,
            "rule_id": self.rule_id,
            "patient_id": self.patient_id,
            "nominal_scheduled_at": self.nominal_scheduled_at,
            "effective_scheduled_at": self.effective_scheduled_at,
            "status": self.status.value,
            "retry_count": self.retry_count,
            "last_attempt_at": self.last_attempt_at,
            "delivery_channel": self.delivery_channel,
            "escalation_task_id": self.escalation_task_id,
        }


@dataclass
class CareTeamEscalationTask:
    task_id: str
    patient_id: str
    team_id: str
    rule_id: str
    instance_id: str
    reason: str
    created_at: str
    synthetic: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return {
            "task_id": self.task_id,
            "patient_id": self.patient_id,
            "team_id": self.team_id,
            "rule_id": self.rule_id,
            "instance_id": self.instance_id,
            "reason": self.reason,
            "created_at": self.created_at,
            "synthetic": self.synthetic,
        }


EXTERNAL_CHANNELS: Sequence[str] = (
    ReminderChannel.EMAIL.value,
    ReminderChannel.SMS.value,
    ReminderChannel.PUSH.value,
)
