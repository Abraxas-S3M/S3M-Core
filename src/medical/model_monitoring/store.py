"""SQLite store for monitoring events, suspensions, and synthetic clinician feedback."""

from __future__ import annotations

import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.medical.model_monitoring.models import RouteSuspensionState
from src.medical.workflow.db import get_medx_workflow_connection, migrate_schema


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def ensure_model_monitoring_schema(conn: Optional[sqlite3.Connection] = None) -> None:
    migrate_schema()
    db = conn or get_medx_workflow_connection()
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS medx_model_monitoring_events (
            event_id TEXT PRIMARY KEY,
            model_id TEXT NOT NULL,
            task_id TEXT NOT NULL DEFAULT '',
            decision TEXT NOT NULL,
            reason TEXT NOT NULL DEFAULT '',
            latency_ms INTEGER NOT NULL DEFAULT 0,
            input_tokens INTEGER NOT NULL DEFAULT 0,
            age_band TEXT NOT NULL DEFAULT 'unspecified',
            sex TEXT NOT NULL DEFAULT 'unspecified',
            language TEXT NOT NULL DEFAULT 'en',
            recorded_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_medx_mm_events_model
            ON medx_model_monitoring_events(model_id, recorded_at);

        CREATE TABLE IF NOT EXISTS medx_model_clinician_feedback (
            feedback_id TEXT PRIMARY KEY,
            request_id TEXT NOT NULL,
            model_id TEXT NOT NULL,
            patient_ref TEXT NOT NULL,
            action TEXT NOT NULL,
            notes TEXT NOT NULL DEFAULT '',
            recorded_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_medx_mm_feedback_model
            ON medx_model_clinician_feedback(model_id, recorded_at);

        CREATE TABLE IF NOT EXISTS medx_model_route_suspensions (
            model_id TEXT PRIMARY KEY,
            suspended INTEGER NOT NULL,
            reason TEXT NOT NULL DEFAULT '',
            suspended_at TEXT NOT NULL DEFAULT '',
            reenabled_at TEXT NOT NULL DEFAULT '',
            reenable_reason TEXT NOT NULL DEFAULT '',
            reenabled_by TEXT NOT NULL DEFAULT ''
        );
        """
    )
    db.commit()


class ModelMonitoringStore:
    def __init__(self, conn: Optional[sqlite3.Connection] = None, *, db_path: Optional[Path] = None) -> None:
        self._conn = conn
        self._db_path = db_path

    @property
    def connection(self) -> sqlite3.Connection:
        if self._conn is None:
            if self._db_path is not None:
                self._db_path.parent.mkdir(parents=True, exist_ok=True)
                self._conn = sqlite3.connect(str(self._db_path))
                self._conn.row_factory = sqlite3.Row
                ensure_model_monitoring_schema(self._conn)
            else:
                ensure_model_monitoring_schema()
                self._conn = get_medx_workflow_connection()
        else:
            ensure_model_monitoring_schema(self._conn)
        return self._conn

    def record_gateway_event(
        self,
        *,
        model_id: str,
        task_id: str,
        decision: str,
        reason: str = "",
        latency_ms: int = 0,
        input_tokens: int = 0,
        age_band: str = "unspecified",
        sex: str = "unspecified",
        language: str = "en",
    ) -> str:
        conn = self.connection
        event_id = str(uuid.uuid4())
        conn.execute(
            """
            INSERT INTO medx_model_monitoring_events (
                event_id, model_id, task_id, decision, reason, latency_ms, input_tokens,
                age_band, sex, language, recorded_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                event_id,
                model_id,
                task_id,
                decision,
                reason,
                int(latency_ms),
                int(input_tokens),
                age_band,
                sex,
                language,
                _utc_now(),
            ),
        )
        conn.commit()
        return event_id

    def record_clinician_feedback(
        self,
        *,
        request_id: str,
        model_id: str,
        patient_ref: str,
        action: str,
        notes: str = "",
    ) -> str:
        conn = self.connection
        feedback_id = str(uuid.uuid4())
        conn.execute(
            """
            INSERT INTO medx_model_clinician_feedback (
                feedback_id, request_id, model_id, patient_ref, action, notes, recorded_at
            ) VALUES (?,?,?,?,?,?,?)
            """,
            (feedback_id, request_id, model_id, patient_ref, action, notes, _utc_now()),
        )
        conn.commit()
        return feedback_id

    def list_events(self, *, model_id: Optional[str] = None, limit: int = 500) -> List[Dict[str, Any]]:
        conn = self.connection
        if model_id:
            rows = conn.execute(
                """
                SELECT * FROM medx_model_monitoring_events
                WHERE model_id = ? ORDER BY recorded_at DESC LIMIT ?
                """,
                (model_id, int(limit)),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM medx_model_monitoring_events ORDER BY recorded_at DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
        return [dict(r) for r in rows]

    def list_feedback(self, *, model_id: Optional[str] = None, limit: int = 500) -> List[Dict[str, Any]]:
        conn = self.connection
        if model_id:
            rows = conn.execute(
                """
                SELECT * FROM medx_model_clinician_feedback
                WHERE model_id = ? ORDER BY recorded_at DESC LIMIT ?
                """,
                (model_id, int(limit)),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM medx_model_clinician_feedback ORDER BY recorded_at DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
        return [dict(r) for r in rows]

    def suspend_route(self, model_id: str, *, reason: str) -> RouteSuspensionState:
        conn = self.connection
        now = _utc_now()
        conn.execute(
            """
            INSERT INTO medx_model_route_suspensions (
                model_id, suspended, reason, suspended_at, reenabled_at, reenable_reason, reenabled_by
            ) VALUES (?, 1, ?, ?, '', '', '')
            ON CONFLICT(model_id) DO UPDATE SET
                suspended = 1,
                reason = excluded.reason,
                suspended_at = excluded.suspended_at,
                reenabled_at = '',
                reenable_reason = '',
                reenabled_by = ''
            """,
            (model_id, reason, now),
        )
        conn.commit()
        return RouteSuspensionState(model_id=model_id, suspended=True, reason=reason, suspended_at=now)

    def reenable_route(self, model_id: str, *, reason: str, actor: str) -> RouteSuspensionState:
        conn = self.connection
        now = _utc_now()
        conn.execute(
            """
            INSERT INTO medx_model_route_suspensions (
                model_id, suspended, reason, suspended_at, reenabled_at, reenable_reason, reenabled_by
            ) VALUES (?, 0, '', '', ?, ?, ?)
            ON CONFLICT(model_id) DO UPDATE SET
                suspended = 0,
                reenabled_at = excluded.reenabled_at,
                reenable_reason = excluded.reenable_reason,
                reenabled_by = excluded.reenabled_by
            """,
            (model_id, now, reason, actor),
        )
        conn.commit()
        return RouteSuspensionState(
            model_id=model_id,
            suspended=False,
            reenabled_at=now,
            reenable_reason=reason,
            reenabled_by=actor,
        )

    def get_suspension(self, model_id: str) -> RouteSuspensionState:
        conn = self.connection
        row = conn.execute(
            "SELECT * FROM medx_model_route_suspensions WHERE model_id = ?",
            (model_id,),
        ).fetchone()
        if row is None:
            return RouteSuspensionState(model_id=model_id, suspended=False)
        return RouteSuspensionState(
            model_id=model_id,
            suspended=bool(row["suspended"]),
            reason=row["reason"] or "",
            suspended_at=row["suspended_at"] or "",
            reenabled_at=row["reenabled_at"] or "",
            reenable_reason=row["reenable_reason"] or "",
            reenabled_by=row["reenabled_by"] or "",
        )

    def list_suspensions(self) -> List[RouteSuspensionState]:
        conn = self.connection
        rows = conn.execute("SELECT * FROM medx_model_route_suspensions ORDER BY model_id ASC").fetchall()
        return [
            RouteSuspensionState(
                model_id=r["model_id"],
                suspended=bool(r["suspended"]),
                reason=r["reason"] or "",
                suspended_at=r["suspended_at"] or "",
                reenabled_at=r["reenabled_at"] or "",
                reenable_reason=r["reenable_reason"] or "",
                reenabled_by=r["reenabled_by"] or "",
            )
            for r in rows
        ]
