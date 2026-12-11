"""SQLite persistence for reminder rules, instances, templates, and escalation tasks."""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from threading import RLock
from typing import Any, Dict, Iterator, List, Optional

from src.medical.reminders.models import (
    CareTeamEscalationTask,
    InstanceStatus,
    ReminderInstance,
    ReminderKind,
    ReminderRule,
    ReminderTemplateVersion,
    RoutineWindowPreference,
    TemplateApprovalStatus,
)


def _dumps(obj: Any) -> str:
    return json.dumps(obj, separators=(",", ":"), sort_keys=True)


def _loads(raw: Optional[str], default: Any) -> Any:
    if not raw:
        return default
    return json.loads(raw)


class ReminderStore:
    def __init__(self, db_path: str = ":memory:") -> None:
        self._path = db_path
        self._lock = RLock()
        if db_path != ":memory:":
            parent = os.path.dirname(db_path)
            if parent:
                os.makedirs(parent, exist_ok=True)
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._migrate()

    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            yield self._conn
            self._conn.commit()

    def _migrate(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS reminder_template (
                template_version_id TEXT PRIMARY KEY,
                body TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS reminder_rule (
                rule_id TEXT PRIMARY KEY,
                patient_id TEXT NOT NULL,
                body TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_reminder_rule_patient ON reminder_rule(patient_id);
            CREATE TABLE IF NOT EXISTS reminder_instance (
                instance_id TEXT PRIMARY KEY,
                rule_id TEXT NOT NULL,
                patient_id TEXT NOT NULL,
                body TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_reminder_instance_rule ON reminder_instance(rule_id);
            CREATE INDEX IF NOT EXISTS idx_reminder_instance_status ON reminder_instance(patient_id);
            CREATE TABLE IF NOT EXISTS routine_window (
                preference_id TEXT PRIMARY KEY,
                patient_id TEXT NOT NULL,
                body TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS escalation_task (
                task_id TEXT PRIMARY KEY,
                body TEXT NOT NULL
            );
            """
        )

    def save_template(self, tpl: ReminderTemplateVersion) -> None:
        with self._tx():
            self._conn.execute(
                "INSERT OR REPLACE INTO reminder_template(template_version_id, body) VALUES (?,?)",
                (tpl.template_version_id, _dumps(tpl.to_dict())),
            )

    def get_template(self, template_version_id: str) -> Optional[ReminderTemplateVersion]:
        row = self._conn.execute(
            "SELECT body FROM reminder_template WHERE template_version_id=?",
            (template_version_id,),
        ).fetchone()
        if row is None:
            return None
        data = _loads(row["body"], {})
        return ReminderTemplateVersion(
            template_version_id=data["template_version_id"],
            template_key=data["template_key"],
            version=int(data["version"]),
            language=data["language"],
            body=data["body"],
            status=TemplateApprovalStatus(data["status"]),
            approver_id=data["approver_id"],
            approved_at=data.get("approved_at"),
            intended_use=data["intended_use"],
        )

    def list_templates_for_key(self, template_key: str) -> List[ReminderTemplateVersion]:
        rows = self._conn.execute("SELECT body FROM reminder_template").fetchall()
        out: List[ReminderTemplateVersion] = []
        for row in rows:
            data = _loads(row["body"], {})
            if data.get("template_key") == template_key:
                out.append(
                    ReminderTemplateVersion(
                        template_version_id=data["template_version_id"],
                        template_key=data["template_key"],
                        version=int(data["version"]),
                        language=data["language"],
                        body=data["body"],
                        status=TemplateApprovalStatus(data["status"]),
                        approver_id=data["approver_id"],
                        approved_at=data.get("approved_at"),
                        intended_use=data["intended_use"],
                    )
                )
        return out

    def save_rule(self, rule: ReminderRule) -> None:
        with self._tx():
            self._conn.execute(
                "INSERT OR REPLACE INTO reminder_rule(rule_id, patient_id, body) VALUES (?,?,?)",
                (rule.rule_id, rule.patient_id, _dumps(rule.to_dict())),
            )

    def get_rule(self, rule_id: str) -> Optional[ReminderRule]:
        row = self._conn.execute(
            "SELECT body FROM reminder_rule WHERE rule_id=?", (rule_id,)
        ).fetchone()
        if row is None:
            return None
        return _rule_from_dict(_loads(row["body"], {}))

    def list_rules_for_patient(self, patient_id: str) -> List[ReminderRule]:
        rows = self._conn.execute(
            "SELECT body FROM reminder_rule WHERE patient_id=?", (patient_id,)
        ).fetchall()
        return [_rule_from_dict(_loads(r["body"], {})) for r in rows]

    def save_instance(self, inst: ReminderInstance) -> None:
        with self._tx():
            self._conn.execute(
                "INSERT OR REPLACE INTO reminder_instance(instance_id, rule_id, patient_id, body) VALUES (?,?,?,?)",
                (inst.instance_id, inst.rule_id, inst.patient_id, _dumps(inst.to_dict())),
            )

    def get_instance(self, instance_id: str) -> Optional[ReminderInstance]:
        row = self._conn.execute(
            "SELECT body FROM reminder_instance WHERE instance_id=?", (instance_id,)
        ).fetchone()
        if row is None:
            return None
        return _instance_from_dict(_loads(row["body"], {}))

    def list_instances_for_rule(self, rule_id: str) -> List[ReminderInstance]:
        rows = self._conn.execute(
            "SELECT body FROM reminder_instance WHERE rule_id=?", (rule_id,)
        ).fetchall()
        return [_instance_from_dict(_loads(r["body"], {})) for r in rows]

    def list_pending_instances_before(self, *, before_iso: str) -> List[ReminderInstance]:
        rows = self._conn.execute("SELECT body FROM reminder_instance").fetchall()
        out: List[ReminderInstance] = []
        for row in rows:
            inst = _instance_from_dict(_loads(row["body"], {}))
            if inst.status == InstanceStatus.PENDING and inst.effective_scheduled_at <= before_iso:
                out.append(inst)
        return out

    def save_routine_preference(self, pref: RoutineWindowPreference) -> None:
        with self._tx():
            self._conn.execute(
                "INSERT OR REPLACE INTO routine_window(preference_id, patient_id, body) VALUES (?,?,?)",
                (pref.preference_id, pref.patient_id, _dumps(pref.to_dict())),
            )

    def list_routine_preferences(self, patient_id: str) -> List[RoutineWindowPreference]:
        rows = self._conn.execute(
            "SELECT body FROM routine_window WHERE patient_id=?", (patient_id,)
        ).fetchall()
        out: List[RoutineWindowPreference] = []
        for row in rows:
            data = _loads(row["body"], {})
            out.append(
                RoutineWindowPreference(
                    preference_id=data["preference_id"],
                    patient_id=data["patient_id"],
                    label=data["label"],
                    timezone=data["timezone"],
                    window_start=data["window_start"],
                    window_end=data["window_end"],
                    shift_policy=data["shift_policy"],
                )
            )
        return out

    def save_escalation_task(self, task: CareTeamEscalationTask) -> None:
        with self._tx():
            self._conn.execute(
                "INSERT OR REPLACE INTO escalation_task(task_id, body) VALUES (?,?)",
                (task.task_id, _dumps(task.to_dict())),
            )

    def list_escalation_tasks(self, *, patient_id: Optional[str] = None) -> List[CareTeamEscalationTask]:
        rows = self._conn.execute("SELECT body FROM escalation_task").fetchall()
        out: List[CareTeamEscalationTask] = []
        for row in rows:
            data = _loads(row["body"], {})
            if patient_id and data.get("patient_id") != patient_id:
                continue
            out.append(
                CareTeamEscalationTask(
                    task_id=data["task_id"],
                    patient_id=data["patient_id"],
                    team_id=data["team_id"],
                    rule_id=data["rule_id"],
                    instance_id=data["instance_id"],
                    reason=data["reason"],
                    created_at=data["created_at"],
                )
            )
        return out


def _rule_from_dict(data: Dict[str, Any]) -> ReminderRule:
    qh = data.get("quiet_hours")
    quiet: Optional[tuple[str, str]] = None
    if qh and len(qh) == 2:
        quiet = (str(qh[0]), str(qh[1]))
    return ReminderRule(
        rule_id=data["rule_id"],
        patient_id=data["patient_id"],
        reminder_kind=ReminderKind(data["reminder_kind"]),
        rrule=data.get("rrule"),
        fire_at=data.get("fire_at"),
        timezone=data["timezone"],
        channels=tuple(data.get("channels") or ("in_app",)),
        quiet_hours=quiet,
        language=data.get("language") or "en",
        template_key=data["template_key"],
        template_version_id=data["template_version_id"],
        linked_resource=dict(data.get("linked_resource") or {}),
        critical=bool(data.get("critical")),
        escalation_team_id=data.get("escalation_team_id"),
        metadata=dict(data.get("metadata") or {}),
        max_patient_retries=int(data.get("max_patient_retries", 2)),
    )


def _instance_from_dict(data: Dict[str, Any]) -> ReminderInstance:
    return ReminderInstance(
        instance_id=data["instance_id"],
        rule_id=data["rule_id"],
        patient_id=data["patient_id"],
        nominal_scheduled_at=data["nominal_scheduled_at"],
        effective_scheduled_at=data["effective_scheduled_at"],
        status=InstanceStatus(data["status"]),
        retry_count=int(data.get("retry_count", 0)),
        last_attempt_at=data.get("last_attempt_at"),
        delivery_channel=data.get("delivery_channel"),
        escalation_task_id=data.get("escalation_task_id"),
    )
