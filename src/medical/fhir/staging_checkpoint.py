"""Durable checkpoint store for MEDX FHIR staging connector — no PHI in operational rows."""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Mapping, Optional


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def default_checkpoint_db_path() -> str:
    override = (os.environ.get("S3M_MEDX_FHIR_STAGING_CHECKPOINT_DB") or "").strip()
    if override:
        return override
    return str(Path("data/medical/medx_fhir_staging_checkpoint.db"))


@dataclass(frozen=True)
class PageCheckpoint:
    page_id: str
    status: str
    import_idempotency_key: str
    bundle_digest: str
    intake_key: str
    error_code: Optional[str]
    updated_at: str


class MedxFhirStagingCheckpointStore:
    """Tracks paginated pull progress so restart resumes without double-committing intake."""

    def __init__(self, db_path: str = ":memory:") -> None:
        self.db_path = db_path
        self._lock = threading.Lock()
        self._mem_conn: Optional[sqlite3.Connection] = None
        if db_path != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        else:
            self._mem_conn = sqlite3.connect(":memory:", check_same_thread=False)
            self._mem_conn.row_factory = sqlite3.Row
        self._init_schema()

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        if self._mem_conn is not None:
            yield self._mem_conn
            self._mem_conn.commit()
            return
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._conn() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS connector_state (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    last_cursor TEXT,
                    last_successful_sync_at TEXT,
                    active_run_id TEXT,
                    processing_stage TEXT NOT NULL DEFAULT 'idle'
                );
                INSERT OR IGNORE INTO connector_state (id, processing_stage) VALUES (1, 'idle');
                CREATE TABLE IF NOT EXISTS sync_runs (
                    run_id TEXT PRIMARY KEY,
                    started_at TEXT NOT NULL,
                    completed_at TEXT,
                    status TEXT NOT NULL,
                    pages_committed INTEGER NOT NULL DEFAULT 0,
                    pages_failed INTEGER NOT NULL DEFAULT 0,
                    detail_json TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS page_checkpoints (
                    page_id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    import_idempotency_key TEXT NOT NULL,
                    bundle_digest TEXT NOT NULL,
                    intake_key TEXT NOT NULL,
                    error_code TEXT,
                    first_seen_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS pending_queue (
                    pending_id TEXT PRIMARY KEY,
                    page_id TEXT NOT NULL,
                    reason_code TEXT NOT NULL,
                    enqueued_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS site_conformance (
                    site_id TEXT PRIMARY KEY,
                    configured_contract_version TEXT NOT NULL,
                    verified_contract_version TEXT,
                    conformance_json TEXT NOT NULL,
                    conformance_digest TEXT NOT NULL,
                    evaluated_at TEXT NOT NULL,
                    contract_review_status TEXT NOT NULL DEFAULT 'active',
                    review_changes_json TEXT NOT NULL DEFAULT '[]',
                    frozen_cursor TEXT
                );
                """
            )

    def reset(self) -> None:
        with self._lock, self._conn() as conn:
            conn.execute("DELETE FROM pending_queue")
            conn.execute("DELETE FROM page_checkpoints")
            conn.execute("DELETE FROM sync_runs")
            conn.execute("DELETE FROM site_conformance")
            conn.execute(
                "UPDATE connector_state SET last_cursor=NULL, last_successful_sync_at=NULL, "
                "active_run_id=NULL, processing_stage='idle' WHERE id=1"
            )

    def get_connector_state(self) -> Dict[str, Any]:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM connector_state WHERE id = 1").fetchone()
            return dict(row) if row else {}

    def set_processing_stage(self, stage: str, *, run_id: Optional[str] = None) -> None:
        with self._lock, self._conn() as conn:
            if run_id is not None:
                conn.execute(
                    "UPDATE connector_state SET processing_stage=?, active_run_id=? WHERE id=1",
                    (stage, run_id),
                )
            else:
                conn.execute(
                    "UPDATE connector_state SET processing_stage=? WHERE id=1",
                    (stage,),
                )

    def begin_run(self, run_id: str) -> None:
        now = _utc_now()
        with self._lock, self._conn() as conn:
            conn.execute(
                """
                INSERT INTO sync_runs (run_id, started_at, status, detail_json)
                VALUES (?, ?, 'in_progress', '{}')
                """,
                (run_id, now),
            )
            conn.execute(
                "UPDATE connector_state SET active_run_id=?, processing_stage='pulling' WHERE id=1",
                (run_id,),
            )

    def complete_run(
        self,
        run_id: str,
        *,
        status: str,
        pages_committed: int,
        pages_failed: int,
        detail: Mapping[str, Any],
    ) -> None:
        now = _utc_now()
        with self._lock, self._conn() as conn:
            conn.execute(
                """
                UPDATE sync_runs
                SET completed_at=?, status=?, pages_committed=?, pages_failed=?, detail_json=?
                WHERE run_id=?
                """,
                (now, status, pages_committed, pages_failed, json.dumps(dict(detail)), run_id),
            )
            conn.execute(
                "UPDATE connector_state SET processing_stage='idle', active_run_id=NULL WHERE id=1"
            )
            if status == "completed":
                conn.execute(
                    "UPDATE connector_state SET last_successful_sync_at=? WHERE id=1",
                    (now,),
                )

    def record_page_success(
        self,
        *,
        page_id: str,
        import_idempotency_key: str,
        bundle_digest: str,
        intake_key: str,
        next_cursor: Optional[str],
    ) -> None:
        now = _utc_now()
        with self._lock, self._conn() as conn:
            conn.execute(
                """
                INSERT INTO page_checkpoints (
                    page_id, status, import_idempotency_key, bundle_digest, intake_key,
                    error_code, first_seen_at, updated_at
                ) VALUES (?, 'committed', ?, ?, ?, NULL, ?, ?)
                ON CONFLICT(page_id) DO UPDATE SET
                    status='committed',
                    bundle_digest=excluded.bundle_digest,
                    intake_key=excluded.intake_key,
                    error_code=NULL,
                    updated_at=excluded.updated_at
                """,
                (page_id, import_idempotency_key, bundle_digest, intake_key, now, now),
            )
            conn.execute("DELETE FROM pending_queue WHERE page_id=?", (page_id,))
            conn.execute("UPDATE connector_state SET last_cursor=? WHERE id=1", (next_cursor,))

    def record_page_failure(
        self,
        *,
        page_id: str,
        import_idempotency_key: str,
        error_code: str,
    ) -> None:
        now = _utc_now()
        with self._lock, self._conn() as conn:
            conn.execute(
                """
                INSERT INTO page_checkpoints (
                    page_id, status, import_idempotency_key, bundle_digest, intake_key,
                    error_code, first_seen_at, updated_at
                ) VALUES (?, 'failed', ?, '', '', ?, ?, ?)
                ON CONFLICT(page_id) DO UPDATE SET
                    status='failed',
                    error_code=excluded.error_code,
                    updated_at=excluded.updated_at
                """,
                (page_id, import_idempotency_key, error_code, now, now),
            )
            pending_id = f"pending-{page_id}"
            conn.execute(
                """
                INSERT INTO pending_queue (pending_id, page_id, reason_code, enqueued_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(pending_id) DO UPDATE SET reason_code=excluded.reason_code, enqueued_at=excluded.enqueued_at
                """,
                (pending_id, page_id, error_code, now),
            )

    def get_page_checkpoint(self, page_id: str) -> Optional[PageCheckpoint]:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM page_checkpoints WHERE page_id=?", (page_id,)).fetchone()
            if not row:
                return None
            return PageCheckpoint(
                page_id=str(row["page_id"]),
                status=str(row["status"]),
                import_idempotency_key=str(row["import_idempotency_key"]),
                bundle_digest=str(row["bundle_digest"]),
                intake_key=str(row["intake_key"]),
                error_code=(str(row["error_code"]) if row["error_code"] else None),
                updated_at=str(row["updated_at"]),
            )

    def list_failed_batches(self, *, limit: int = 20) -> List[Dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                """
                SELECT page_id, error_code, updated_at FROM page_checkpoints
                WHERE status = 'failed' ORDER BY updated_at DESC LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def list_pending(self, *, limit: int = 50) -> List[Dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT pending_id, page_id, reason_code, enqueued_at FROM pending_queue ORDER BY enqueued_at LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def list_committed_pages(self, *, limit: int = 100) -> List[Dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute(
                """
                SELECT page_id, intake_key, import_idempotency_key, updated_at
                FROM page_checkpoints WHERE status='committed'
                ORDER BY first_seen_at ASC LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def save_site_conformance(
        self,
        *,
        site_id: str,
        configured_contract_version: str,
        conformance: Mapping[str, Any],
        conformance_digest: str,
        verified_contract_version: Optional[str],
    ) -> None:
        now = _utc_now()
        with self._lock, self._conn() as conn:
            conn.execute(
                """
                INSERT INTO site_conformance (
                    site_id, configured_contract_version, verified_contract_version,
                    conformance_json, conformance_digest, evaluated_at, contract_review_status
                ) VALUES (?, ?, ?, ?, ?, ?, 'active')
                ON CONFLICT(site_id) DO UPDATE SET
                    configured_contract_version=excluded.configured_contract_version,
                    verified_contract_version=excluded.verified_contract_version,
                    conformance_json=excluded.conformance_json,
                    conformance_digest=excluded.conformance_digest,
                    evaluated_at=excluded.evaluated_at
                """,
                (
                    site_id,
                    configured_contract_version,
                    verified_contract_version,
                    json.dumps(dict(conformance)),
                    conformance_digest,
                    now,
                ),
            )

    def get_site_conformance(self, site_id: str) -> Optional[Dict[str, Any]]:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM site_conformance WHERE site_id = ?", (site_id,)).fetchone()
            if not row:
                return None
            data = dict(row)
            data["conformance"] = json.loads(str(row["conformance_json"] or "{}"))
            return data

    def begin_contract_review(
        self,
        site_id: str,
        *,
        frozen_cursor: Optional[str],
        changes: List[str],
    ) -> None:
        now = _utc_now()
        with self._lock, self._conn() as conn:
            conn.execute(
                """
                INSERT INTO site_conformance (
                    site_id, configured_contract_version, verified_contract_version,
                    conformance_json, conformance_digest, evaluated_at,
                    contract_review_status, review_changes_json, frozen_cursor
                ) VALUES (?, '', NULL, '{}', '', ?, 'pending_review', ?, ?)
                ON CONFLICT(site_id) DO UPDATE SET
                    contract_review_status='pending_review',
                    review_changes_json=excluded.review_changes_json,
                    frozen_cursor=excluded.frozen_cursor
                """,
                (site_id, now, json.dumps(list(changes)), frozen_cursor),
            )

    def clear_contract_review(self, site_id: str) -> None:
        with self._lock, self._conn() as conn:
            conn.execute(
                """
                UPDATE site_conformance SET
                    contract_review_status='active',
                    review_changes_json='[]'
                WHERE site_id=?
                """,
                (site_id,),
            )

    def contract_review_blocks_sync(self, site_id: str) -> Optional[Dict[str, Any]]:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT contract_review_status, review_changes_json, frozen_cursor FROM site_conformance WHERE site_id=?",
                (site_id,),
            ).fetchone()
            if not row or str(row["contract_review_status"]) != "pending_review":
                return None
            return {
                "status": "pending_review",
                "changes": json.loads(str(row["review_changes_json"] or "[]")),
                "frozen_cursor": row["frozen_cursor"],
            }


_CHECKPOINT_SINGLETON: Optional[MedxFhirStagingCheckpointStore] = None
_CHECKPOINT_LOCK = threading.Lock()


def get_staging_checkpoint_store(*, db_path: Optional[str] = None) -> MedxFhirStagingCheckpointStore:
    global _CHECKPOINT_SINGLETON
    if db_path is not None:
        return MedxFhirStagingCheckpointStore(db_path=db_path)
    with _CHECKPOINT_LOCK:
        if _CHECKPOINT_SINGLETON is None:
            _CHECKPOINT_SINGLETON = MedxFhirStagingCheckpointStore(db_path=default_checkpoint_db_path())
        return _CHECKPOINT_SINGLETON


def clear_staging_checkpoint_singleton() -> None:
    global _CHECKPOINT_SINGLETON
    with _CHECKPOINT_LOCK:
        _CHECKPOINT_SINGLETON = None