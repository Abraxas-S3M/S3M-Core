"""Reminder engine — materialize instances, deliver, retry, and escalate critical misses."""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple
from uuid import uuid4

from src.medical.reminders.consent import ConsentRequiredError, channels_allowed_for_patient
from src.medical.reminders.delivery import (
    DeliveryAdapter,
    InAppDeliveryAdapter,
    RecordedFakeAdapter,
)
from src.medical.reminders.models import (
    CareTeamEscalationTask,
    InstanceStatus,
    ReminderInstance,
    ReminderKind,
    ReminderRule,
    ReminderTemplateVersion,
    RoutineWindowPreference,
)
from src.medical.reminders.scheduling import effective_fire_time, expand_rule_occurrences
from src.medical.reminders.store import ReminderStore
from src.medical.reminders.templates import TemplateRegistry

_CONSENT_CATEGORY = "reminder_delivery"
_CONSENT_PURPOSE = "routine_care_reminders"


class ReminderEngine:
    def __init__(
        self,
        *,
        store: ReminderStore,
        in_app: Optional[InAppDeliveryAdapter] = None,
        email: Optional[RecordedFakeAdapter] = None,
        sms: Optional[RecordedFakeAdapter] = None,
        push: Optional[RecordedFakeAdapter] = None,
    ) -> None:
        self._store = store
        self._templates = TemplateRegistry(store)
        self._in_app = in_app or InAppDeliveryAdapter()
        self._email = email or RecordedFakeAdapter("email")
        self._sms = sms or RecordedFakeAdapter("sms")
        self._push = push or RecordedFakeAdapter("push")

    @property
    def in_app_adapter(self) -> InAppDeliveryAdapter:
        return self._in_app

    @property
    def email_adapter(self) -> RecordedFakeAdapter:
        return self._email

    @property
    def sms_adapter(self) -> RecordedFakeAdapter:
        return self._sms

    def _now_iso(self) -> str:
        return datetime.now(timezone.utc).isoformat()

    def register_template(self, tpl: ReminderTemplateVersion) -> None:
        self._templates.register(tpl)

    def set_routine_preference(self, pref: RoutineWindowPreference) -> None:
        from src.medical.platform_hooks import append_audit

        self._store.save_routine_preference(pref)
        append_audit("reminders", "routine_preference_saved", pref.to_dict())

    def register_rule_from_schedule(
        self,
        *,
        patient_id: str,
        reminder_kind: str,
        template_key: str,
        timezone: str,
        rrule: Optional[str],
        fire_at: Optional[str],
        channels: Sequence[str],
        quiet_hours: Optional[Tuple[str, str]],
        language: str,
        linked_resource: Mapping[str, str],
        critical: bool,
        escalation_team_id: Optional[str],
        metadata: Mapping[str, Any],
    ) -> str:
        tpl = self._templates.resolve_approved(template_key=template_key, language=language)
        rule_id = f"rule-{uuid4().hex[:12]}"
        kind = ReminderKind(reminder_kind)
        rule = ReminderRule(
            rule_id=rule_id,
            patient_id=patient_id,
            reminder_kind=kind,
            rrule=rrule,
            fire_at=fire_at,
            timezone=timezone,
            channels=tuple(channels),
            quiet_hours=quiet_hours,
            language=language,
            template_key=template_key,
            template_version_id=tpl.template_version_id,
            linked_resource=dict(linked_resource),
            critical=critical,
            escalation_team_id=escalation_team_id,
        )
        rule.metadata.update(dict(metadata))
        self._store.save_rule(rule)
        self.materialize_instances(rule_id=rule_id, horizon_days=30)
        return rule_id

    def materialize_instances(self, *, rule_id: str, horizon_days: int = 14) -> List[str]:
        rule = self._store.get_rule(rule_id)
        if rule is None:
            raise LookupError(rule_id)
        now = datetime.now(timezone.utc)
        end = now + timedelta(days=horizon_days)
        range_start = now - timedelta(days=1)
        range_end = end
        if rule.fire_at:
            from dateutil import parser as date_parser

            fire = date_parser.isoparse(rule.fire_at)
            if fire.tzinfo is None:
                fire = fire.replace(tzinfo=timezone.utc)
            range_start = min(range_start, fire - timedelta(days=1))
            range_end = max(range_end, fire + timedelta(days=1))
        prefs = self._store.list_routine_preferences(rule.patient_id)
        created: List[str] = []
        for nominal in expand_rule_occurrences(
            rrule=rule.rrule,
            fire_at=rule.fire_at,
            timezone=rule.timezone,
            range_start=range_start,
            range_end=range_end,
        ):
            effective = effective_fire_time(
                nominal,
                timezone=rule.timezone,
                quiet_hours=rule.quiet_hours,
                routine_prefs=prefs,
            )
            instance_id = f"inst-{uuid4().hex[:12]}"
            inst = ReminderInstance(
                instance_id=instance_id,
                rule_id=rule.rule_id,
                patient_id=rule.patient_id,
                nominal_scheduled_at=nominal.isoformat(),
                effective_scheduled_at=effective.isoformat(),
                status=InstanceStatus.PENDING,
            )
            self._store.save_instance(inst)
            created.append(instance_id)
        return created

    def _adapter_for(self, channel: str) -> DeliveryAdapter:
        if channel == "in_app":
            return self._in_app
        if channel == "email":
            return self._email
        if channel == "sms":
            return self._sms
        if channel == "push":
            return self._push
        raise ValueError(f"unsupported channel: {channel}")

    def run_due(self, *, as_of: Optional[str] = None, simulate_miss: bool = False) -> Dict[str, Any]:
        """Process pending instances due at or before ``as_of`` (UTC ISO)."""
        cutoff = as_of or self._now_iso()
        pending = self._store.list_pending_instances_before(before_iso=cutoff)
        delivered = 0
        missed = 0
        escalated = 0
        for inst in pending:
            rule = self._store.get_rule(inst.rule_id)
            if rule is None:
                continue
            outcome = self._attempt_delivery(inst, rule, simulate_miss=simulate_miss)
            if outcome == "delivered":
                delivered += 1
            elif outcome == "missed":
                missed += 1
            elif outcome == "escalated":
                escalated += 1
        return {
            "as_of": cutoff,
            "delivered": delivered,
            "missed": missed,
            "escalated": escalated,
        }

    def _attempt_delivery(
        self,
        inst: ReminderInstance,
        rule: ReminderRule,
        *,
        simulate_miss: bool,
    ) -> str:
        inst.last_attempt_at = self._now_iso()
        if simulate_miss:
            return self._mark_missed(inst, rule)
        body = self._templates.render_body(template_version_id=rule.template_version_id)
        subject_key = f"reminder.{rule.reminder_kind.value}.subject"
        from src.medical.platform_hooks import t

        subject = t(subject_key, rule.language)
        allowed = channels_allowed_for_patient(
            patient_id=rule.patient_id,
            category=_CONSENT_CATEGORY,
            purpose=_CONSENT_PURPOSE,
            requested=set(rule.channels),
        )
        channel = None
        for ch in rule.channels:
            if ch == "in_app":
                channel = ch
                break
            if ch in allowed:
                channel = ch
                break
        if channel is None:
            if any(c in rule.channels for c in ("email", "sms", "push")):
                inst.status = InstanceStatus.MISSED
                inst.delivery_channel = None
                self._store.save_instance(inst)
                from src.medical.platform_hooks import append_audit

                append_audit(
                    "reminders",
                    "delivery_denied_no_consent",
                    {"instance_id": inst.instance_id, "channels": list(rule.channels)},
                )
                return self._after_miss(inst, rule)
            return self._mark_missed(inst, rule)

        try:
            if channel in ("email", "sms", "push"):
                channels_allowed_for_patient(
                    patient_id=rule.patient_id,
                    category=_CONSENT_CATEGORY,
                    purpose=_CONSENT_PURPOSE,
                    requested={channel},
                )
            result = self._adapter_for(channel).send(
                patient_id=rule.patient_id,
                subject=subject,
                body=body,
                metadata={"instance_id": inst.instance_id, "rule_id": rule.rule_id},
            )
        except ConsentRequiredError:
            inst.status = InstanceStatus.MISSED
            self._store.save_instance(inst)
            return self._after_miss(inst, rule)

        if result.success:
            inst.status = InstanceStatus.DELIVERED
            inst.delivery_channel = channel
            self._store.save_instance(inst)
            from src.medical.platform_hooks import append_audit

            append_audit(
                "reminders",
                "reminder_delivered",
                {"instance_id": inst.instance_id, "channel": channel},
            )
            return "delivered"
        return self._mark_missed(inst, rule)

    def _mark_missed(self, inst: ReminderInstance, rule: ReminderRule) -> str:
        inst.status = InstanceStatus.MISSED
        self._store.save_instance(inst)
        return self._after_miss(inst, rule)

    def _after_miss(self, inst: ReminderInstance, rule: ReminderRule) -> str:
        inst.retry_count += 1
        if inst.retry_count <= rule.max_patient_retries:
            inst.status = InstanceStatus.PENDING
            # Backoff retry — shift effective time forward 30 minutes (synthetic).
            base = datetime.fromisoformat(inst.effective_scheduled_at.replace("Z", "+00:00"))
            inst.effective_scheduled_at = (base + timedelta(minutes=30)).isoformat()
            self._store.save_instance(inst)
            from src.medical.platform_hooks import append_audit

            append_audit(
                "reminders",
                "reminder_retry_scheduled",
                {"instance_id": inst.instance_id, "retry_count": inst.retry_count},
            )
            return "missed"
        if rule.critical and rule.escalation_team_id:
            task_id = f"ctask-{uuid4().hex[:12]}"
            task = CareTeamEscalationTask(
                task_id=task_id,
                patient_id=rule.patient_id,
                team_id=rule.escalation_team_id,
                rule_id=rule.rule_id,
                instance_id=inst.instance_id,
                reason="missed_critical_reminder_after_retries",
                created_at=self._now_iso(),
            )
            self._store.save_escalation_task(task)
            inst.status = InstanceStatus.ESCALATED
            inst.escalation_task_id = task_id
            self._store.save_instance(inst)
            from src.medical.platform_hooks import append_audit

            append_audit(
                "reminders",
                "reminder_escalated_to_care_team",
                task.to_dict(),
            )
            return "escalated"
        inst.status = InstanceStatus.MISSED
        self._store.save_instance(inst)
        return "missed"


@lru_cache(maxsize=1)
def get_reminder_engine() -> ReminderEngine:
    path = (os.environ.get("S3M_MEDX_REMINDERS_DB") or "").strip()
    if not path:
        path = "data/medical/reminders/reminders.sqlite3"
    store = ReminderStore(path if path != ":memory:" else ":memory:")
    return ReminderEngine(store=store)


def reset_reminder_engine_cache() -> None:
    get_reminder_engine.cache_clear()
