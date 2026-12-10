"""SQLite MEDX store — separate connections safe via WAL; migrations fail closed on error."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock
from typing import Any, Dict, Generator, List, Optional

from src.medical.persistence.migrations import CURRENT_SCHEMA_VERSION, run_migrations

_DEFAULT_DB = Path("data/medx_workflow.db")


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def revision_key(*, tenant_id: str, source_id: str, opaque_revision: str, content_sha256: str) -> str:
    raw = f"{tenant_id}|{source_id}|{opaque_revision}|{content_sha256}"
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


@dataclass
class DeliveryRecord:
    tenant_id: str
    delivery_id: str
    source_id: str
    opaque_revision: str
    revision_seq: Optional[int]
    content_sha256: str
    status: str
    received_at: str
    learned_at: Optional[str]
    rejection_reason: Optional[str]
    patient_id: Optional[str]


class MedxPersistenceStore:
    def __init__(self, db_path: str | Path | None = None) -> None:
        path = Path(db_path or os.environ.get("MEDX_DB_PATH") or _DEFAULT_DB)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db_path = path
        self._lock = RLock()
        self._conn = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._configure()

    def _configure(self) -> None:
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute("PRAGMA synchronous=NORMAL;")
            self._conn.execute("BEGIN IMMEDIATE;")
            try:
                run_migrations(self._conn)
                self._conn.execute("COMMIT;")
            except Exception:
                self._conn.execute("ROLLBACK;")
                raise

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def schema_version(self) -> int:
        row = self._conn.execute("SELECT version FROM schema_version LIMIT 1;").fetchone()
        return int(row[0]) if row else 0

    @contextmanager
    def transaction(self) -> Generator[sqlite3.Connection, None, None]:
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE;")
            try:
                yield self._conn
                self._conn.execute("COMMIT;")
            except Exception:
                self._conn.execute("ROLLBACK;")
                raise

    def connection(self) -> sqlite3.Connection:
        return self._conn

    def get_delivery(self, *, tenant_id: str, delivery_id: str) -> Optional[DeliveryRecord]:
        row = self._conn.execute(
            """
            SELECT tenant_id, delivery_id, source_id, opaque_revision, revision_seq,
                   content_sha256, status, received_at, learned_at, rejection_reason, patient_id
            FROM deliveries WHERE tenant_id = ? AND delivery_id = ?;
            """,
            (tenant_id, delivery_id),
        ).fetchone()
        if row is None:
            return None
        return DeliveryRecord(
            tenant_id=str(row["tenant_id"]),
            delivery_id=str(row["delivery_id"]),
            source_id=str(row["source_id"]),
            opaque_revision=str(row["opaque_revision"]),
            revision_seq=row["revision_seq"],
            content_sha256=str(row["content_sha256"]),
            status=str(row["status"]),
            received_at=str(row["received_at"]),
            learned_at=row["learned_at"],
            rejection_reason=row["rejection_reason"],
            patient_id=row["patient_id"],
        )

    def insert_delivery(
        self,
        conn: sqlite3.Connection,
        *,
        tenant_id: str,
        delivery_id: str,
        source_id: str,
        opaque_revision: str,
        revision_seq: Optional[int],
        content_sha256: str,
        bundle_json: str,
        status: str,
        received_at: str,
        learned_at: Optional[str],
        rejection_reason: Optional[str],
        patient_id: Optional[str],
    ) -> None:
        conn.execute(
            """
            INSERT INTO deliveries (
                tenant_id, delivery_id, source_id, opaque_revision, revision_seq,
                content_sha256, bundle_json, received_at, learned_at, status,
                rejection_reason, patient_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                tenant_id,
                delivery_id,
                source_id,
                opaque_revision,
                revision_seq,
                content_sha256,
                bundle_json,
                received_at,
                learned_at,
                status,
                rejection_reason,
                patient_id,
            ),
        )

    def upsert_source_head(
        self,
        conn: sqlite3.Connection,
        *,
        tenant_id: str,
        source_id: str,
        opaque_revision: str,
        content_sha256: str,
        learned_at: str,
    ) -> None:
        conn.execute(
            """
            INSERT INTO source_heads (tenant_id, source_id, opaque_revision, content_sha256, learned_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(tenant_id, source_id) DO UPDATE SET
                opaque_revision = excluded.opaque_revision,
                content_sha256 = excluded.content_sha256,
                learned_at = excluded.learned_at;
            """,
            (tenant_id, source_id, opaque_revision, content_sha256, learned_at),
        )

    def get_source_head(self, *, tenant_id: str, source_id: str) -> Optional[Dict[str, str]]:
        row = self._conn.execute(
            """
            SELECT opaque_revision, content_sha256, learned_at
            FROM source_heads WHERE tenant_id = ? AND source_id = ?;
            """,
            (tenant_id, source_id),
        ).fetchone()
        if row is None:
            return None
        return {
            "opaque_revision": str(row["opaque_revision"]),
            "content_sha256": str(row["content_sha256"]),
            "learned_at": str(row["learned_at"]),
        }

    def competing_revision_content(
        self, *, tenant_id: str, source_id: str, opaque_revision: str, content_sha256: str
    ) -> bool:
        row = self._conn.execute(
            """
            SELECT content_sha256 FROM deliveries
            WHERE tenant_id = ? AND source_id = ? AND opaque_revision = ? AND status = 'accepted'
            LIMIT 1;
            """,
            (tenant_id, source_id, opaque_revision),
        ).fetchone()
        if row is None:
            return False
        return str(row["content_sha256"]) != content_sha256

    def max_accepted_revision_seq(self, *, tenant_id: str, source_id: str) -> Optional[int]:
        row = self._conn.execute(
            """
            SELECT MAX(revision_seq) AS mx FROM deliveries
            WHERE tenant_id = ? AND source_id = ? AND status = 'accepted';
            """,
            (tenant_id, source_id),
        ).fetchone()
        if row is None or row["mx"] is None:
            return None
        return int(row["mx"])

    def upsert_finding(
        self,
        conn: sqlite3.Connection,
        *,
        tenant_id: str,
        patient_id: str,
        source_revision_key: str,
        external_id: str,
        display_summary: str,
        restricted: bool,
        producer_id: Optional[str],
        payload: Dict[str, Any],
    ) -> str:
        finding_id = payload.get("finding_id") or str(
            uuid.uuid5(uuid.NAMESPACE_URL, f"{tenant_id}:{external_id}")
        )
        conn.execute(
            """
            INSERT INTO findings (
                finding_id, tenant_id, patient_id, source_revision_key, external_id,
                display_summary, restricted, producer_id, payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(finding_id) DO UPDATE SET
                source_revision_key = excluded.source_revision_key,
                display_summary = excluded.display_summary,
                restricted = excluded.restricted,
                producer_id = excluded.producer_id,
                payload_json = excluded.payload_json;
            """,
            (
                finding_id,
                tenant_id,
                patient_id,
                source_revision_key,
                external_id,
                display_summary,
                1 if restricted else 0,
                producer_id,
                json.dumps(payload, sort_keys=True),
            ),
        )
        return str(finding_id)

    def list_findings(self, *, tenant_id: str, include_restricted: bool = False) -> List[Dict[str, Any]]:
        rows = self._conn.execute(
            """
            SELECT finding_id, patient_id, source_revision_key, external_id,
                   display_summary, restricted, producer_id, payload_json
            FROM findings WHERE tenant_id = ?;
            """,
            (tenant_id,),
        ).fetchall()
        out: List[Dict[str, Any]] = []
        for row in rows:
            if int(row["restricted"]) and not include_restricted:
                continue
            payload = json.loads(str(row["payload_json"]))
            out.append(
                {
                    "finding_id": row["finding_id"],
                    "patient_id": row["patient_id"],
                    "source_revision_key": row["source_revision_key"],
                    "external_id": row["external_id"],
                    "display_summary": row["display_summary"],
                    "restricted": bool(row["restricted"]),
                    "producer_id": row["producer_id"],
                    "payload": payload,
                }
            )
        return out

    def record_amendment_impact(
        self,
        conn: sqlite3.Connection,
        *,
        tenant_id: str,
        logical_key: str,
        source_revision_key: str,
        learned_at: str,
    ) -> str:
        impact_id = str(uuid.uuid4())
        conn.execute(
            """
            INSERT OR IGNORE INTO amendment_impacts (
                impact_id, tenant_id, logical_key, source_revision_key, learned_at
            ) VALUES (?, ?, ?, ?, ?);
            """,
            (impact_id, tenant_id, logical_key, source_revision_key, learned_at),
        )
        return impact_id

    @staticmethod
    def patient_id_from_logical_key(logical_key: str) -> Optional[str]:
        marker = ":condition:"
        if marker in logical_key:
            return logical_key.split(marker, 1)[0]
        return None

    def get_follow_up_task(self, task_id: str) -> Optional[Dict[str, Any]]:
        row = self._conn.execute(
            """
            SELECT task_id, tenant_id, logical_key, state, owner_actor_id,
                   closure_revision_key, created_at, updated_at
            FROM follow_up_tasks WHERE task_id = ?;
            """,
            (task_id,),
        ).fetchone()
        if row is None:
            return None
        data = dict(row)
        data["patient_id"] = self.patient_id_from_logical_key(str(data.get("logical_key") or ""))
        return data

    def get_or_create_task(
        self,
        conn: sqlite3.Connection,
        *,
        tenant_id: str,
        logical_key: str,
        now: str,
    ) -> Dict[str, Any]:
        row = conn.execute(
            """
            SELECT task_id, state, owner_actor_id, closure_revision_key, created_at, updated_at
            FROM follow_up_tasks
            WHERE tenant_id = ? AND logical_key = ? AND state != 'superseded'
            ORDER BY updated_at DESC LIMIT 1;
            """,
            (tenant_id, logical_key),
        ).fetchone()
        if row is not None:
            return dict(row)
        task_id = str(uuid.uuid4())
        conn.execute(
            """
            INSERT INTO follow_up_tasks (
                task_id, tenant_id, logical_key, state, owner_actor_id,
                closure_revision_key, created_at, updated_at
            ) VALUES (?, ?, ?, 'open', NULL, NULL, ?, ?);
            """,
            (task_id, tenant_id, logical_key, now, now),
        )
        return {
            "task_id": task_id,
            "state": "open",
            "owner_actor_id": None,
            "closure_revision_key": None,
            "created_at": now,
            "updated_at": now,
        }

    def update_task_state(
        self,
        conn: sqlite3.Connection,
        *,
        task_id: str,
        state: str,
        owner_actor_id: Optional[str] = None,
        closure_revision_key: Optional[str] = None,
        now: Optional[str] = None,
    ) -> None:
        ts = now or _utc_now()
        conn.execute(
            """
            UPDATE follow_up_tasks
            SET state = ?, owner_actor_id = COALESCE(?, owner_actor_id),
                closure_revision_key = COALESCE(?, closure_revision_key),
                updated_at = ?
            WHERE task_id = ?;
            """,
            (state, owner_actor_id, closure_revision_key, ts, task_id),
        )

    def list_open_tasks(self, *, tenant_id: str) -> List[Dict[str, Any]]:
        rows = self._conn.execute(
            """
            SELECT task_id, logical_key, state, owner_actor_id, closure_revision_key,
                   created_at, updated_at
            FROM follow_up_tasks
            WHERE tenant_id = ? AND state IN ('open', 'pending', 'reopened');
            """,
            (tenant_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def logical_open_task_count(self, *, tenant_id: str) -> int:
        row = self._conn.execute(
            """
            SELECT COUNT(DISTINCT logical_key) AS cnt FROM follow_up_tasks
            WHERE tenant_id = ? AND state IN ('open', 'pending', 'reopened');
            """,
            (tenant_id,),
        ).fetchone()
        return int(row["cnt"]) if row else 0

    def add_review(
        self,
        conn: sqlite3.Connection,
        *,
        task_id: str,
        actor_id: str,
        verdict: str,
        payload: Dict[str, Any],
        recorded_at: Optional[str] = None,
    ) -> str:
        review_id = str(uuid.uuid4())
        conn.execute(
            """
            INSERT INTO task_reviews (review_id, task_id, actor_id, verdict, recorded_at, payload_json)
            VALUES (?, ?, ?, ?, ?, ?);
            """,
            (review_id, task_id, actor_id, verdict, recorded_at or _utc_now(), json.dumps(payload, sort_keys=True)),
        )
        return review_id

    def list_reviews(self, *, task_id: str) -> List[Dict[str, Any]]:
        rows = self._conn.execute(
            """
            SELECT review_id, actor_id, verdict, recorded_at, payload_json
            FROM task_reviews WHERE task_id = ? ORDER BY recorded_at;
            """,
            (task_id,),
        ).fetchall()
        out: List[Dict[str, Any]] = []
        for row in rows:
            out.append(
                {
                    "review_id": row["review_id"],
                    "actor_id": row["actor_id"],
                    "verdict": row["verdict"],
                    "recorded_at": row["recorded_at"],
                    "payload": json.loads(str(row["payload_json"])),
                }
            )
        return out

    def get_accepted_delivery_by_revision_key(
        self, *, tenant_id: str, source_revision_key: str
    ) -> Optional[Dict[str, Any]]:
        """Resolve an immutable revision key to the accepted delivery row and bundle payload."""
        rows = self._conn.execute(
            """
            SELECT tenant_id, delivery_id, source_id, opaque_revision, revision_seq,
                   content_sha256, bundle_json, patient_id, learned_at
            FROM deliveries
            WHERE tenant_id = ? AND status = 'accepted';
            """,
            (tenant_id,),
        ).fetchall()
        for row in rows:
            key = revision_key(
                tenant_id=str(row["tenant_id"]),
                source_id=str(row["source_id"]),
                opaque_revision=str(row["opaque_revision"]),
                content_sha256=str(row["content_sha256"]),
            )
            if key != source_revision_key:
                continue
            return {
                "tenant_id": str(row["tenant_id"]),
                "delivery_id": str(row["delivery_id"]),
                "source_id": str(row["source_id"]),
                "opaque_revision": str(row["opaque_revision"]),
                "revision_seq": row["revision_seq"],
                "content_sha256": str(row["content_sha256"]),
                "bundle": json.loads(str(row["bundle_json"])),
                "patient_id": row["patient_id"],
                "learned_at": row["learned_at"],
                "source_revision_key": key,
            }
        return None

    def insert_producer_evidence_snapshot(
        self,
        conn: sqlite3.Connection,
        *,
        snapshot_id: str,
        tenant_id: str,
        patient_id: str,
        bounded_task: str,
        purpose: str,
        committed_revision_key: str,
        snapshot_version: str,
        policy_version: str,
        issued_at: str,
        anchors: List[Dict[str, Any]],
    ) -> None:
        conn.execute(
            """
            INSERT INTO producer_evidence_snapshots (
                snapshot_id, tenant_id, patient_id, bounded_task, purpose,
                committed_revision_key, snapshot_version, policy_version, issued_at, anchors_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                snapshot_id,
                tenant_id,
                patient_id,
                bounded_task,
                purpose,
                committed_revision_key,
                snapshot_version,
                policy_version,
                issued_at,
                json.dumps(anchors, sort_keys=True),
            ),
        )

    def get_producer_evidence_snapshot(self, *, tenant_id: str, snapshot_id: str) -> Optional[Dict[str, Any]]:
        row = self._conn.execute(
            """
            SELECT snapshot_id, tenant_id, patient_id, bounded_task, purpose,
                   committed_revision_key, snapshot_version, policy_version, issued_at,
                   anchors_json, invalidated_at
            FROM producer_evidence_snapshots
            WHERE tenant_id = ? AND snapshot_id = ?;
            """,
            (tenant_id, snapshot_id),
        ).fetchone()
        if row is None:
            return None
        return {
            "snapshot_id": str(row["snapshot_id"]),
            "tenant_id": str(row["tenant_id"]),
            "patient_id": str(row["patient_id"]),
            "bounded_task": str(row["bounded_task"]),
            "purpose": str(row["purpose"]),
            "committed_revision_key": str(row["committed_revision_key"]),
            "snapshot_version": str(row["snapshot_version"]),
            "policy_version": str(row["policy_version"]),
            "issued_at": str(row["issued_at"]),
            "anchors": json.loads(str(row["anchors_json"])),
            "invalidated_at": row["invalidated_at"],
        }

    def find_producer_submission_by_dedupe(
        self, *, tenant_id: str, snapshot_id: str, dedupe_key: str
    ) -> Optional[str]:
        row = self._conn.execute(
            """
            SELECT submission_id FROM producer_submissions
            WHERE tenant_id = ? AND snapshot_id = ? AND dedupe_key = ?
            LIMIT 1;
            """,
            (tenant_id, snapshot_id, dedupe_key),
        ).fetchone()
        return str(row["submission_id"]) if row else None

    def save_producer_submission(
        self,
        *,
        tenant_id: str,
        contract: Dict[str, Any],
        validated_at: Optional[str] = None,
        status: str = "recorded",
        snapshot_id: Optional[str] = None,
        dedupe_key: Optional[str] = None,
        rejection_reasons: Optional[List[str]] = None,
    ) -> str:
        submission_id = str(uuid.uuid4())
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO producer_submissions (
                    submission_id, tenant_id, contract_json, validated_at,
                    status, snapshot_id, dedupe_key, rejection_reasons_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    submission_id,
                    tenant_id,
                    json.dumps(contract, sort_keys=True),
                    validated_at or _utc_now(),
                    status,
                    snapshot_id,
                    dedupe_key,
                    json.dumps(rejection_reasons or [], ensure_ascii=True),
                ),
            )
        return submission_id

    def upsert_evidence_snapshot(
        self,
        conn: sqlite3.Connection,
        *,
        snapshot_id: str,
        tenant_id: str,
        patient_id: str,
        snapshot: Dict[str, Any],
        created_at: Optional[str] = None,
    ) -> None:
        conn.execute(
            """
            INSERT INTO evidence_snapshots (snapshot_id, tenant_id, patient_id, snapshot_json, revoked_at, created_at)
            VALUES (?, ?, ?, ?, NULL, ?)
            ON CONFLICT(snapshot_id) DO UPDATE SET
                tenant_id = excluded.tenant_id,
                patient_id = excluded.patient_id,
                snapshot_json = excluded.snapshot_json;
            """,
            (
                snapshot_id,
                tenant_id,
                patient_id,
                json.dumps(snapshot, sort_keys=True),
                created_at or _utc_now(),
            ),
        )

    def get_evidence_snapshot(self, *, snapshot_id: str) -> Optional[Dict[str, Any]]:
        row = self._conn.execute(
            """
            SELECT snapshot_id, tenant_id, patient_id, snapshot_json, revoked_at, created_at
            FROM evidence_snapshots WHERE snapshot_id = ?;
            """,
            (snapshot_id,),
        ).fetchone()
        if row is None:
            return None
        return {
            "snapshot_id": str(row["snapshot_id"]),
            "tenant_id": str(row["tenant_id"]),
            "patient_id": str(row["patient_id"]),
            "snapshot": json.loads(str(row["snapshot_json"])),
            "revoked_at": row["revoked_at"],
            "created_at": str(row["created_at"]),
        }

    def revoke_evidence_snapshot(self, *, snapshot_id: str) -> bool:
        with self.transaction() as conn:
            cur = conn.execute(
                """
                UPDATE evidence_snapshots SET revoked_at = ? WHERE snapshot_id = ? AND revoked_at IS NULL;
                """,
                (_utc_now(), snapshot_id),
            )
            return cur.rowcount > 0

    def get_specialist_run_by_fingerprint(self, *, request_fingerprint: str) -> Optional[Dict[str, Any]]:
        row = self._conn.execute(
            """
            SELECT run_id, request_fingerprint, tenant_id, patient_id, task_id, snapshot_id,
                   policy_version, status, outcome, proposal_id, created_at, updated_at
            FROM specialist_task_runs WHERE request_fingerprint = ?;
            """,
            (request_fingerprint,),
        ).fetchone()
        return self._row_to_specialist_run(row) if row else None

    def get_specialist_run(self, *, run_id: str) -> Optional[Dict[str, Any]]:
        row = self._conn.execute(
            """
            SELECT run_id, request_fingerprint, tenant_id, patient_id, task_id, snapshot_id,
                   policy_version, status, outcome, proposal_id, created_at, updated_at
            FROM specialist_task_runs WHERE run_id = ?;
            """,
            (run_id,),
        ).fetchone()
        return self._row_to_specialist_run(row) if row else None

    @staticmethod
    def _row_to_specialist_run(row: sqlite3.Row) -> Dict[str, Any]:
        return {
            "run_id": str(row["run_id"]),
            "request_fingerprint": str(row["request_fingerprint"]),
            "tenant_id": str(row["tenant_id"]),
            "patient_id": str(row["patient_id"]),
            "task_id": str(row["task_id"]),
            "snapshot_id": str(row["snapshot_id"]),
            "policy_version": str(row["policy_version"]),
            "status": str(row["status"]),
            "outcome": row["outcome"],
            "proposal_id": row["proposal_id"],
            "created_at": str(row["created_at"]),
            "updated_at": str(row["updated_at"]),
        }

    def insert_specialist_run(
        self,
        conn: sqlite3.Connection,
        *,
        run_id: str,
        request_fingerprint: str,
        tenant_id: str,
        patient_id: str,
        task_id: str,
        snapshot_id: str,
        policy_version: str,
        status: str,
        outcome: Optional[str] = None,
        proposal_id: Optional[str] = None,
        created_at: Optional[str] = None,
    ) -> None:
        ts = created_at or _utc_now()
        conn.execute(
            """
            INSERT INTO specialist_task_runs (
                run_id, request_fingerprint, tenant_id, patient_id, task_id, snapshot_id,
                policy_version, status, outcome, proposal_id, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                run_id,
                request_fingerprint,
                tenant_id,
                patient_id,
                task_id,
                snapshot_id,
                policy_version,
                status,
                outcome,
                proposal_id,
                ts,
                ts,
            ),
        )

    def update_specialist_run(
        self,
        conn: sqlite3.Connection,
        *,
        run_id: str,
        status: str,
        outcome: Optional[str],
        proposal_id: Optional[str] = None,
    ) -> None:
        conn.execute(
            """
            UPDATE specialist_task_runs
            SET status = ?, outcome = ?, proposal_id = COALESCE(?, proposal_id), updated_at = ?
            WHERE run_id = ?;
            """,
            (status, outcome, proposal_id, _utc_now(), run_id),
        )

    def append_route_decision(
        self,
        conn: sqlite3.Connection,
        *,
        run_id: str,
        decision: Dict[str, Any],
        decision_id: Optional[str] = None,
    ) -> str:
        did = decision_id or str(uuid.uuid4())
        conn.execute(
            """
            INSERT INTO specialist_route_decisions (decision_id, run_id, decision_json, created_at)
            VALUES (?, ?, ?, ?);
            """,
            (did, run_id, json.dumps(decision, sort_keys=True), _utc_now()),
        )
        return did

    def list_route_decisions(self, *, run_id: str) -> List[Dict[str, Any]]:
        rows = self._conn.execute(
            """
            SELECT decision_id, decision_json, created_at
            FROM specialist_route_decisions WHERE run_id = ? ORDER BY created_at;
            """,
            (run_id,),
        ).fetchall()
        out: List[Dict[str, Any]] = []
        for row in rows:
            out.append(
                {
                    "decision_id": str(row["decision_id"]),
                    "decision": json.loads(str(row["decision_json"])),
                    "created_at": str(row["created_at"]),
                }
            )
        return out

    def store_specialist_proposal(
        self,
        conn: sqlite3.Connection,
        *,
        proposal_id: str,
        run_id: str,
        tenant_id: str,
        contract: Dict[str, Any],
    ) -> None:
        conn.execute(
            """
            INSERT INTO specialist_proposals (proposal_id, run_id, tenant_id, contract_json, stored_at)
            VALUES (?, ?, ?, ?, ?);
            """,
            (proposal_id, run_id, tenant_id, json.dumps(contract, sort_keys=True), _utc_now()),
        )

    def get_arbitration_batch(self, batch_id: str) -> Optional[Dict[str, Any]]:
        row = self._conn.execute(
            "SELECT * FROM arbitration_batches WHERE batch_id = ?;",
            (batch_id,),
        ).fetchone()
        return dict(row) if row else None

    def list_validated_outputs(self, batch_id: str) -> List[Dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT * FROM specialist_validated_outputs WHERE batch_id = ? ORDER BY created_at;",
            (batch_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def upsert_arbitration_comparison(
        self,
        conn: sqlite3.Connection,
        *,
        comparison_id: str,
        batch_id: str,
        tenant_id: str,
        patient_id: str,
        status: str,
        payload: Dict[str, Any],
    ) -> bool:
        now = _utc_now()
        cur = conn.execute(
            """
            INSERT INTO arbitration_comparisons (
                comparison_id, batch_id, tenant_id, patient_id, status,
                payload_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(comparison_id) DO UPDATE SET
                payload_json = excluded.payload_json,
                status = excluded.status,
                updated_at = excluded.updated_at;
            """,
            (
                comparison_id,
                batch_id,
                tenant_id,
                patient_id,
                status,
                json.dumps(payload, sort_keys=True),
                now,
                now,
            ),
        )
        return bool(cur.rowcount)

    def get_arbitration_comparison(self, comparison_id: str) -> Optional[Dict[str, Any]]:
        row = self._conn.execute(
            "SELECT * FROM arbitration_comparisons WHERE comparison_id = ?;",
            (comparison_id,),
        ).fetchone()
        return dict(row) if row else None

    def list_arbitration_comparisons(
        self,
        *,
        tenant_id: str,
        patient_id: str,
        batch_id: Optional[str],
        status: Optional[str],
    ) -> List[Dict[str, Any]]:
        query = """
            SELECT * FROM arbitration_comparisons
            WHERE tenant_id = ? AND patient_id = ?
        """
        params: List[Any] = [tenant_id, patient_id]
        if batch_id:
            query += " AND batch_id = ?"
            params.append(batch_id)
        if status:
            query += " AND status = ?"
            params.append(status)
        query += " ORDER BY created_at ASC;"
        rows = self._conn.execute(query, params).fetchall()
        return [dict(r) for r in rows]

    def insert_arbitration_record(
        self,
        conn: sqlite3.Connection,
        *,
        record_id: str,
        comparison_id: str,
        batch_id: str,
        tenant_id: str,
        patient_id: str,
        authorized_by: str,
        payload: Dict[str, Any],
    ) -> None:
        conn.execute(
            """
            INSERT INTO arbitration_records (
                record_id, comparison_id, batch_id, tenant_id, patient_id,
                authorized_by, payload_json, authorized_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                record_id,
                comparison_id,
                batch_id,
                tenant_id,
                patient_id,
                authorized_by,
                json.dumps(payload, sort_keys=True),
                _utc_now(),
            ),
        )

    def flag_arbitration_reconsideration(
        self, *, tenant_id: str, source_revision_key: str, reason: str
    ) -> int:
        flagged = 0
        pattern = f'%"source_revision_key": "{source_revision_key}"%'
        rows = self._conn.execute(
            """
            SELECT comparison_id FROM arbitration_comparisons
            WHERE tenant_id = ? AND payload_json LIKE ?;
            """,
            (tenant_id, pattern),
        ).fetchall()
        with self.transaction() as conn:
            for row in rows:
                flag_id = str(uuid.uuid4())
                conn.execute(
                    """
                    INSERT OR IGNORE INTO arbitration_reconsideration (
                        flag_id, tenant_id, source_revision_key, comparison_id, reason, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?);
                    """,
                    (flag_id, tenant_id, source_revision_key, row["comparison_id"], reason, _utc_now()),
                )
                flagged += 1
        return flagged

    def insert_model_gateway_decision(
        self,
        *,
        request_id: str,
        tenant_id: str,
        task_id: str,
        data_class: str,
        strategy: str,
        status: str,
        decision: Dict[str, Any],
        response: Optional[Dict[str, Any]] = None,
    ) -> None:
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO model_gateway_decisions (
                    request_id, tenant_id, task_id, data_class, strategy, status,
                    decision_json, response_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    request_id,
                    tenant_id,
                    task_id,
                    data_class,
                    strategy,
                    status,
                    json.dumps(decision, sort_keys=True),
                    json.dumps(response, sort_keys=True) if response is not None else None,
                    _utc_now(),
                ),
            )

    def get_model_gateway_decision(self, request_id: str) -> Optional[Dict[str, Any]]:
        row = self._conn.execute(
            "SELECT * FROM model_gateway_decisions WHERE request_id = ?;",
            (request_id,),
        ).fetchone()
        if row is None:
            return None
        out = dict(row)
        out["decision"] = json.loads(str(out.pop("decision_json")))
        raw_response = out.pop("response_json")
        out["response"] = json.loads(raw_response) if raw_response else None
        return out

    def add_provider_spend(
        self,
        *,
        tenant_id: str,
        provider_id: str,
        month_key: str,
        delta_usd: float,
    ) -> float:
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO model_gateway_provider_spend (tenant_id, provider_id, month_key, spend_usd)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(tenant_id, provider_id, month_key) DO UPDATE SET
                    spend_usd = spend_usd + excluded.spend_usd;
                """,
                (tenant_id, provider_id, month_key, delta_usd),
            )
            row = conn.execute(
                """
                SELECT spend_usd FROM model_gateway_provider_spend
                WHERE tenant_id = ? AND provider_id = ? AND month_key = ?;
                """,
                (tenant_id, provider_id, month_key),
            ).fetchone()
        return float(row[0]) if row else 0.0

    def list_provider_spend(
        self, *, tenant_id: str, month_key: str
    ) -> Dict[str, float]:
        rows = self._conn.execute(
            """
            SELECT provider_id, spend_usd FROM model_gateway_provider_spend
            WHERE tenant_id = ? AND month_key = ?;
            """,
            (tenant_id, month_key),
        ).fetchall()
        return {str(row["provider_id"]): float(row["spend_usd"]) for row in rows}

    def reset_all(self) -> None:
        with self.transaction() as conn:
            for table in (
                "model_gateway_provider_spend",
                "model_gateway_decisions",
                "arbitration_reconsideration",
                "arbitration_records",
                "arbitration_comparisons",
                "specialist_validated_outputs",
                "arbitration_batches",
                "specialist_proposals",
                "specialist_route_decisions",
                "specialist_task_runs",
                "producer_evidence_snapshots",
                "evidence_snapshots",
                "producer_submissions",
                "task_reviews",
                "follow_up_tasks",
                "amendment_impacts",
                "findings",
                "source_heads",
                "deliveries",
            ):
                conn.execute(f'DELETE FROM "{table}";')


_STORE: Optional[MedxPersistenceStore] = None
_STORE_LOCK = RLock()


def get_medx_store(db_path: str | Path | None = None) -> MedxPersistenceStore:
    global _STORE
    with _STORE_LOCK:
        if db_path is not None:
            return MedxPersistenceStore(db_path)
        if _STORE is None:
            _STORE = MedxPersistenceStore()
        return _STORE


def clear_medx_store_singleton() -> None:
    global _STORE
    with _STORE_LOCK:
        if _STORE is not None:
            _STORE.close()
        _STORE = None