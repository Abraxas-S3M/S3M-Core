"""Clinician-authored handoff package to simulated receiving hospital."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from src.medical.hospital_acceptance.constants import HANDOFF_SCHEMA


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _digest(payload: Dict[str, Any]) -> str:
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


class ClinicalHandoffStore:
    def __init__(self, db_path: Path) -> None:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(db_path))
        self._conn.row_factory = sqlite3.Row
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS clinician_handoff (
                handoff_id TEXT PRIMARY KEY,
                sender_site_id TEXT NOT NULL,
                receiver_site_id TEXT NOT NULL,
                patient_id TEXT NOT NULL,
                checkpoint_id TEXT NOT NULL,
                payload_digest TEXT NOT NULL,
                state TEXT NOT NULL,
                idempotency_key TEXT NOT NULL UNIQUE,
                created_at TEXT NOT NULL,
                approved_at TEXT,
                received_at TEXT
            );
            """
        )
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def draft_handoff(
        self,
        *,
        sender_site_id: str,
        receiver_site_id: str,
        patient_id: str,
        checkpoint_id: str,
        export_body: Dict[str, Any],
        author_actor_id: str,
    ) -> Dict[str, Any]:
        handoff_id = f"handoff-{uuid.uuid4().hex[:16]}"
        payload = {
            "handoff_schema": HANDOFF_SCHEMA,
            "sender_site_id": sender_site_id,
            "receiver_site_id": receiver_site_id,
            "patient_id": patient_id,
            "checkpoint_id": checkpoint_id,
            "author_actor_id": author_actor_id,
            "export": export_body,
        }
        digest = _digest(payload)
        self._conn.execute(
            """
            INSERT INTO clinician_handoff
            (handoff_id, sender_site_id, receiver_site_id, patient_id, checkpoint_id,
             payload_digest, state, idempotency_key, created_at)
            VALUES (?,?,?,?,?,?,?,?,?);
            """,
            (
                handoff_id,
                sender_site_id,
                receiver_site_id,
                patient_id,
                checkpoint_id,
                digest,
                "pending_approval",
                f"{sender_site_id}:{checkpoint_id}",
                _utc_now(),
            ),
        )
        self._conn.commit()
        return {"handoff_id": handoff_id, "state": "pending_approval", "payload_digest": digest}

    def approve(self, handoff_id: str, *, approver_id: str) -> Dict[str, Any]:
        row = self._get(handoff_id)
        if row["state"] != "pending_approval":
            raise ValueError("handoff_not_pending_approval")
        self._conn.execute(
            "UPDATE clinician_handoff SET state=?, approved_at=? WHERE handoff_id=?;",
            ("approved", _utc_now(), handoff_id),
        )
        self._conn.commit()
        return {"handoff_id": handoff_id, "state": "approved", "approver_id": approver_id}

    def receive(self, handoff_id: str, *, receiver_actor_id: str, idempotency_key: str) -> Dict[str, Any]:
        existing = self._conn.execute(
            "SELECT handoff_id, state, received_at FROM clinician_handoff WHERE idempotency_key=?;",
            (idempotency_key,),
        ).fetchone()
        if existing and existing["handoff_id"] != handoff_id:
            raise ValueError("idempotency_key_conflict")
        row = self._get(handoff_id)
        if row["state"] == "received":
            return {
                "handoff_id": handoff_id,
                "state": "received",
                "idempotent_replay": True,
                "received_at": row["received_at"],
                "receiver_actor_id": receiver_actor_id,
            }
        if row["state"] != "approved":
            raise ValueError("handoff_not_approved")
        received_at = _utc_now()
        self._conn.execute(
            "UPDATE clinician_handoff SET state=?, received_at=? WHERE handoff_id=?;",
            ("received", received_at, handoff_id),
        )
        self._conn.commit()
        return {
            "handoff_id": handoff_id,
            "state": "received",
            "idempotent_replay": False,
            "received_at": received_at,
            "receiver_actor_id": receiver_actor_id,
        }

    def _get(self, handoff_id: str) -> sqlite3.Row:
        row = self._conn.execute(
            "SELECT * FROM clinician_handoff WHERE handoff_id=?;",
            (handoff_id,),
        ).fetchone()
        if row is None:
            raise ValueError("handoff_not_found")
        return row