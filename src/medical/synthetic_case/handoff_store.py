"""Durable cross-store handoff queue — idempotent consumers with observable pending state."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from src.medical.pet.store import PatientEvidenceStore

_STATE_PENDING = "pending"
_STATE_COMPLETED = "completed"
_STATE_FAILED = "failed"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class SyntheticCaseHandoffStore:
    def __init__(self, evidence_store: PatientEvidenceStore) -> None:
        self._store = evidence_store

    def connection(self):
        return self._store.connection

    def map_identifier(
        self,
        *,
        case_id: str,
        logical_role: str,
        store_name: str,
        external_id: str,
    ) -> None:
        conn = self.connection()
        conn.execute(
            """
            INSERT OR REPLACE INTO synthetic_case_identifier_map
                (case_id, logical_role, store_name, external_id, updated_at)
            VALUES (?, ?, ?, ?, ?);
            """,
            (case_id, logical_role, store_name, external_id, _utc_now()),
        )
        conn.commit()

    def resolve_identifier(
        self, *, case_id: str, logical_role: str, store_name: str
    ) -> Optional[str]:
        row = self.connection().execute(
            """
            SELECT external_id FROM synthetic_case_identifier_map
            WHERE case_id=? AND logical_role=? AND store_name=?;
            """,
            (case_id, logical_role, store_name),
        ).fetchone()
        return str(row["external_id"]) if row else None

    def enqueue(
        self,
        *,
        case_id: str,
        intake_key: str,
        consumer: str,
        idempotency_key: str,
        payload: Dict[str, Any],
    ) -> str:
        conn = self.connection()
        existing = conn.execute(
            "SELECT job_id, state FROM synthetic_case_handoff WHERE idempotency_key=?;",
            (idempotency_key,),
        ).fetchone()
        if existing is not None:
            return str(existing["job_id"])
        job_id = str(uuid.uuid4())
        conn.execute(
            """
            INSERT INTO synthetic_case_handoff
                (job_id, case_id, intake_key, consumer, idempotency_key, state, payload_json,
                 error_message, created_at, completed_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, NULL, ?, NULL);
            """,
            (
                job_id,
                case_id,
                intake_key,
                consumer,
                idempotency_key,
                _STATE_PENDING,
                json.dumps(payload, sort_keys=True),
                _utc_now(),
            ),
        )
        conn.commit()
        return job_id

    def list_pending(self, *, limit: int = 100) -> List[Dict[str, Any]]:
        rows = self.connection().execute(
            """
            SELECT job_id, case_id, intake_key, consumer, idempotency_key, payload_json, state
            FROM synthetic_case_handoff
            WHERE state=?
            ORDER BY created_at ASC, job_id ASC
            LIMIT ?;
            """,
            (_STATE_PENDING, limit),
        ).fetchall()
        out: List[Dict[str, Any]] = []
        for row in rows:
            out.append(
                {
                    "job_id": str(row["job_id"]),
                    "case_id": str(row["case_id"]),
                    "intake_key": str(row["intake_key"]),
                    "consumer": str(row["consumer"]),
                    "idempotency_key": str(row["idempotency_key"]),
                    "payload": json.loads(str(row["payload_json"])),
                    "state": str(row["state"]),
                }
            )
        return out

    def mark_completed(self, job_id: str) -> None:
        conn = self.connection()
        conn.execute(
            """
            UPDATE synthetic_case_handoff
            SET state=?, completed_at=?, error_message=NULL
            WHERE job_id=?;
            """,
            (_STATE_COMPLETED, _utc_now(), job_id),
        )
        conn.commit()

    def requeue_failed(self, *, consumer: str | None = None) -> int:
        """Synthetic rehearsal only: move failed jobs back to pending for recovery drills."""
        conn = self.connection()
        if consumer:
            cur = conn.execute(
                """
                UPDATE synthetic_case_handoff
                SET state=?, error_message=NULL, completed_at=NULL
                WHERE state=? AND consumer=?;
                """,
                (_STATE_PENDING, _STATE_FAILED, consumer),
            )
        else:
            cur = conn.execute(
                """
                UPDATE synthetic_case_handoff
                SET state=?, error_message=NULL, completed_at=NULL
                WHERE state=?;
                """,
                (_STATE_PENDING, _STATE_FAILED),
            )
        conn.commit()
        return int(cur.rowcount)

    def mark_failed(self, job_id: str, message: str) -> None:
        conn = self.connection()
        conn.execute(
            """
            UPDATE synthetic_case_handoff
            SET state=?, error_message=?, completed_at=?
            WHERE job_id=?;
            """,
            (_STATE_FAILED, message[:2000], _utc_now(), job_id),
        )
        conn.commit()

    def pending_count(self) -> int:
        row = self.connection().execute(
            "SELECT COUNT(*) AS c FROM synthetic_case_handoff WHERE state=?;",
            (_STATE_PENDING,),
        ).fetchone()
        return int(row["c"]) if row else 0

    def failed_count(self) -> int:
        row = self.connection().execute(
            "SELECT COUNT(*) AS c FROM synthetic_case_handoff WHERE state=?;",
            (_STATE_FAILED,),
        ).fetchone()
        return int(row["c"]) if row else 0

    def aggregate_counts(self) -> Dict[str, int]:
        rows = self.connection().execute(
            """
            SELECT state, COUNT(*) AS c FROM synthetic_case_handoff GROUP BY state;
            """
        ).fetchall()
        out = {"pending": 0, "completed": 0, "failed": 0}
        for row in rows:
            key = str(row["state"])
            if key in out:
                out[key] = int(row["c"])
        return out

    def oldest_pending_age_seconds(self) -> Optional[float]:
        row = self.connection().execute(
            """
            SELECT created_at FROM synthetic_case_handoff
            WHERE state=? ORDER BY created_at ASC LIMIT 1;
            """,
            (_STATE_PENDING,),
        ).fetchone()
        if row is None:
            return None
        try:
            created = datetime.fromisoformat(str(row["created_at"]))
            if created.tzinfo is None:
                created = created.replace(tzinfo=timezone.utc)
            return (datetime.now(timezone.utc) - created).total_seconds()
        except ValueError:
            return None

    def blocked_consumer(self) -> Tuple[Optional[str], Optional[str]]:
        """First pending or failed consumer in pipeline order — operator drill visibility."""
        row = self.connection().execute(
            """
            SELECT consumer, state, error_message FROM synthetic_case_handoff
            WHERE state IN (?, ?)
            ORDER BY created_at ASC, job_id ASC
            LIMIT 1;
            """,
            (_STATE_PENDING, _STATE_FAILED),
        ).fetchone()
        if row is None:
            return None, None
        err = str(row["error_message"]) if row["error_message"] else None
        return str(row["consumer"]), err

    def list_failed_deliveries(self, *, limit: int = 20) -> List[Dict[str, Any]]:
        rows = self.connection().execute(
            """
            SELECT job_id, consumer, error_message, completed_at
            FROM synthetic_case_handoff WHERE state=?
            ORDER BY completed_at DESC LIMIT ?;
            """,
            (_STATE_FAILED, limit),
        ).fetchall()
        return [
            {
                "job_id": str(r["job_id"]),
                "consumer": str(r["consumer"]),
                "error_code": (str(r["error_message"] or "")[:120] or "delivery_failed"),
                "failed_at": r["completed_at"],
            }
            for r in rows
        ]