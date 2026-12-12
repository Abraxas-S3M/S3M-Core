"""SQLite persistence for AI change requests."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.medical.workflow.db import get_medx_workflow_connection, migrate_schema


def ensure_ai_change_control_schema(conn: Optional[sqlite3.Connection] = None) -> None:
    migrate_schema()
    db = conn or get_medx_workflow_connection()
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS medx_ai_change_requests (
            change_id TEXT PRIMARY KEY,
            kind TEXT NOT NULL,
            target_ref TEXT NOT NULL,
            description TEXT NOT NULL,
            status TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            evaluation_ref TEXT NOT NULL DEFAULT '',
            approval_json TEXT NOT NULL DEFAULT '{}',
            recorded_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        """
    )
    db.commit()


class AiChangeControlStore:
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
                ensure_ai_change_control_schema(self._conn)
            else:
                ensure_ai_change_control_schema()
                self._conn = get_medx_workflow_connection()
        else:
            ensure_ai_change_control_schema(self._conn)
        return self._conn

    def create(
        self,
        *,
        kind: str,
        target_ref: str,
        description: str,
        payload: Dict[str, Any],
    ) -> Dict[str, Any]:
        conn = self.connection
        now = datetime.now(timezone.utc).isoformat()
        change_id = str(uuid.uuid4())
        conn.execute(
            """
            INSERT INTO medx_ai_change_requests (
                change_id, kind, target_ref, description, status, payload_json,
                evaluation_ref, approval_json, recorded_at, updated_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?)
            """,
            (
                change_id,
                kind,
                target_ref,
                description,
                "proposed",
                json.dumps(payload, sort_keys=True),
                "",
                "{}",
                now,
                now,
            ),
        )
        conn.commit()
        return self.get(change_id) or {}

    def get(self, change_id: str) -> Optional[Dict[str, Any]]:
        conn = self.connection
        row = conn.execute(
            "SELECT * FROM medx_ai_change_requests WHERE change_id = ?",
            (change_id,),
        ).fetchone()
        return self._row_to_dict(row) if row else None

    def list_all(self, *, limit: int = 100) -> List[Dict[str, Any]]:
        conn = self.connection
        rows = conn.execute(
            "SELECT * FROM medx_ai_change_requests ORDER BY recorded_at DESC LIMIT ?",
            (int(limit),),
        ).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def update_status(
        self,
        change_id: str,
        *,
        status: str,
        evaluation_ref: str = "",
        approval: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        conn = self.connection
        now = datetime.now(timezone.utc).isoformat()
        approval_json = json.dumps(approval or {}, sort_keys=True)
        conn.execute(
            """
            UPDATE medx_ai_change_requests
            SET status = ?, evaluation_ref = ?, approval_json = ?, updated_at = ?
            WHERE change_id = ?
            """,
            (status, evaluation_ref, approval_json, now, change_id),
        )
        conn.commit()
        row = self.get(change_id)
        if row is None:
            raise KeyError(change_id)
        return row

    @staticmethod
    def _row_to_dict(row: sqlite3.Row) -> Dict[str, Any]:
        return {
            "change_id": row["change_id"],
            "kind": row["kind"],
            "target_ref": row["target_ref"],
            "description": row["description"],
            "status": row["status"],
            "payload": json.loads(row["payload_json"] or "{}"),
            "evaluation_ref": row["evaluation_ref"] or "",
            "approval_record": json.loads(row["approval_json"] or "{}"),
            "recorded_at": row["recorded_at"],
            "updated_at": row["updated_at"],
        }
