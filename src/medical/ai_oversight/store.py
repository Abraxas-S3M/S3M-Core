"""Human-oversight log — model version, prompt hash, inputs, citations, clinician action."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from src.medical.workflow.db import get_medx_workflow_connection, migrate_schema


def ensure_ai_oversight_schema(conn: Optional[sqlite3.Connection] = None) -> None:
    migrate_schema()
    db = conn or get_medx_workflow_connection()
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS medx_ai_oversight_log (
            oversight_id TEXT PRIMARY KEY,
            request_id TEXT NOT NULL,
            patient_ref TEXT NOT NULL,
            model_id TEXT NOT NULL,
            model_version_id TEXT NOT NULL,
            prompt_template_hash TEXT NOT NULL DEFAULT '',
            inputs_ref TEXT NOT NULL DEFAULT '',
            citations_json TEXT NOT NULL DEFAULT '[]',
            gateway_decision TEXT NOT NULL,
            clinician_action TEXT NOT NULL DEFAULT 'pending',
            recorded_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_medx_oversight_patient
            ON medx_ai_oversight_log(patient_ref, recorded_at);
        CREATE INDEX IF NOT EXISTS idx_medx_oversight_model
            ON medx_ai_oversight_log(model_id, recorded_at);
        """
    )
    db.commit()


class AiOversightStore:
    def __init__(self, conn: Optional[sqlite3.Connection] = None) -> None:
        self._conn = conn

    @property
    def connection(self) -> sqlite3.Connection:
        if self._conn is None:
            ensure_ai_oversight_schema()
            self._conn = get_medx_workflow_connection()
        else:
            ensure_ai_oversight_schema(self._conn)
        return self._conn

    def append(
        self,
        *,
        request_id: str,
        patient_ref: str,
        model_id: str,
        model_version_id: str,
        prompt_template_hash: str,
        inputs_ref: str,
        citations: List[str],
        gateway_decision: str,
        clinician_action: str = "pending",
    ) -> str:
        conn = self.connection
        oversight_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc).isoformat()
        conn.execute(
            """
            INSERT INTO medx_ai_oversight_log (
                oversight_id, request_id, patient_ref, model_id, model_version_id,
                prompt_template_hash, inputs_ref, citations_json, gateway_decision,
                clinician_action, recorded_at
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                oversight_id,
                request_id,
                patient_ref,
                model_id,
                model_version_id,
                prompt_template_hash,
                inputs_ref,
                json.dumps(citations, ensure_ascii=False),
                gateway_decision,
                clinician_action,
                now,
            ),
        )
        conn.commit()
        return oversight_id

    def update_clinician_action(self, *, request_id: str, action: str) -> None:
        conn = self.connection
        conn.execute(
            """
            UPDATE medx_ai_oversight_log
            SET clinician_action = ?
            WHERE request_id = ?
            """,
            (action, request_id),
        )
        conn.commit()

    def list_for_patient(self, patient_ref: str, *, limit: int = 100) -> List[Dict[str, Any]]:
        conn = self.connection
        rows = conn.execute(
            """
            SELECT * FROM medx_ai_oversight_log
            WHERE patient_ref = ? ORDER BY recorded_at DESC LIMIT ?
            """,
            (patient_ref, int(limit)),
        ).fetchall()
        return [self._row(r) for r in rows]

    def list_for_model(self, model_id: str, *, limit: int = 100) -> List[Dict[str, Any]]:
        conn = self.connection
        rows = conn.execute(
            """
            SELECT * FROM medx_ai_oversight_log
            WHERE model_id = ? ORDER BY recorded_at DESC LIMIT ?
            """,
            (model_id, int(limit)),
        ).fetchall()
        return [self._row(r) for r in rows]

    @staticmethod
    def _row(row: sqlite3.Row) -> Dict[str, Any]:
        return {
            "oversight_id": row["oversight_id"],
            "request_id": row["request_id"],
            "patient_ref": row["patient_ref"],
            "model_id": row["model_id"],
            "model_version_id": row["model_version_id"],
            "prompt_template_hash": row["prompt_template_hash"],
            "inputs_ref": row["inputs_ref"],
            "citations": json.loads(row["citations_json"] or "[]"),
            "gateway_decision": row["gateway_decision"],
            "clinician_action": row["clinician_action"],
            "recorded_at": row["recorded_at"],
        }
