"""SQLite persistence for FHIR bundle intake — deterministic, no external credentials."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
import os
from pathlib import Path
from typing import Any, Dict, Iterator, List, Mapping, Optional


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def content_digest(payload: Mapping[str, Any]) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


@dataclass
class MedxIntakeStore:
    """Transactional store for bundle imports, original payloads, and workflow rows."""

    db_path: str = ":memory:"
    _lock: threading.Lock = threading.Lock()
    _shared_conn: Optional[sqlite3.Connection] = None

    def __post_init__(self) -> None:
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        else:
            self._shared_conn = sqlite3.connect(":memory:", check_same_thread=False)
            self._shared_conn.row_factory = sqlite3.Row
        self._init_schema()

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        if self._shared_conn is not None:
            yield self._shared_conn
            self._shared_conn.commit()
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
                CREATE TABLE IF NOT EXISTS import_transactions (
                    intake_key TEXT PRIMARY KEY,
                    source_adapter_id TEXT NOT NULL,
                    patient_binding_id TEXT NOT NULL,
                    bundle_digest TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    completed_at TEXT,
                    error_code TEXT,
                    payload_json TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS stored_resources (
                    revision_key TEXT PRIMARY KEY,
                    resource_type TEXT NOT NULL,
                    upstream_id TEXT NOT NULL,
                    version_id TEXT,
                    source_namespace TEXT NOT NULL,
                    source_adapter_id TEXT NOT NULL,
                    patient_binding_id TEXT NOT NULL,
                    original_json TEXT NOT NULL,
                    projection_json TEXT NOT NULL,
                    intake_key TEXT NOT NULL,
                    predecessor_revision_key TEXT
                );
                CREATE TABLE IF NOT EXISTS quarantine_receipts (
                    receipt_id TEXT PRIMARY KEY,
                    intake_key TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    detail_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS medx_findings (
                    finding_id TEXT PRIMARY KEY,
                    patient_binding_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    title TEXT NOT NULL,
                    evidence_locator_json TEXT NOT NULL,
                    intake_key TEXT,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS medx_obligations (
                    obligation_id TEXT PRIMARY KEY,
                    patient_binding_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    title TEXT NOT NULL,
                    intake_key TEXT,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS medx_change_briefs (
                    brief_id TEXT PRIMARY KEY,
                    patient_binding_id TEXT NOT NULL,
                    intake_key TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    detail_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS medx_evidence_items (
                    evidence_id TEXT PRIMARY KEY,
                    patient_binding_id TEXT NOT NULL,
                    intake_key TEXT NOT NULL,
                    locator_json TEXT NOT NULL,
                    excerpt TEXT NOT NULL,
                    detail_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )

    def reset(self) -> None:
        """Clear all intake state — used before deterministic demo runs."""
        with self._lock, self._conn() as conn:
            for table in (
                "medx_evidence_items",
                "medx_change_briefs",
                "medx_obligations",
                "medx_findings",
                "quarantine_receipts",
                "stored_resources",
                "import_transactions",
            ):
                conn.execute(f"DELETE FROM {table}")

    def get_transaction(self, intake_key: str) -> Optional[Dict[str, Any]]:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT * FROM import_transactions WHERE intake_key = ?", (intake_key,)
            ).fetchone()
            return dict(row) if row else None

    def delete_transaction(self, intake_key: str) -> None:
        with self._lock, self._conn() as conn:
            conn.execute("DELETE FROM import_transactions WHERE intake_key = ?", (intake_key,))

    def begin_transaction(
        self,
        *,
        intake_key: str,
        source_adapter_id: str,
        patient_binding_id: str,
        bundle_digest: str,
        payload: Mapping[str, Any],
    ) -> str:
        now = _utc_now()
        with self._lock, self._conn() as conn:
            conn.execute(
                """
                INSERT INTO import_transactions (
                    intake_key, source_adapter_id, patient_binding_id, bundle_digest,
                    status, created_at, payload_json
                ) VALUES (?, ?, ?, ?, 'in_progress', ?, ?)
                """,
                (
                    intake_key,
                    source_adapter_id,
                    patient_binding_id,
                    bundle_digest,
                    now,
                    json.dumps(dict(payload)),
                ),
            )
        return intake_key

    def complete_transaction(
        self,
        intake_key: str,
        *,
        status: str,
        error_code: Optional[str] = None,
    ) -> None:
        now = _utc_now()
        with self._lock, self._conn() as conn:
            conn.execute(
                """
                UPDATE import_transactions
                SET status = ?, completed_at = ?, error_code = ?
                WHERE intake_key = ?
                """,
                (status, now, error_code, intake_key),
            )

    def put_resource(
        self,
        *,
        revision_key: str,
        resource_type: str,
        upstream_id: str,
        version_id: Optional[str],
        source_namespace: str,
        source_adapter_id: str,
        patient_binding_id: str,
        original: Mapping[str, Any],
        projection: Mapping[str, Any],
        intake_key: str,
        predecessor_revision_key: Optional[str],
    ) -> None:
        with self._lock, self._conn() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO stored_resources (
                    revision_key, resource_type, upstream_id, version_id,
                    source_namespace, source_adapter_id, patient_binding_id,
                    original_json, projection_json, intake_key, predecessor_revision_key
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    revision_key,
                    resource_type,
                    upstream_id,
                    version_id,
                    source_namespace,
                    source_adapter_id,
                    patient_binding_id,
                    json.dumps(dict(original)),
                    json.dumps(dict(projection)),
                    intake_key,
                    predecessor_revision_key,
                ),
            )

    def add_quarantine_receipt(
        self,
        *,
        receipt_id: str,
        intake_key: str,
        reason: str,
        detail: Mapping[str, Any],
    ) -> None:
        with self._lock, self._conn() as conn:
            conn.execute(
                """
                INSERT INTO quarantine_receipts (receipt_id, intake_key, reason, detail_json, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (receipt_id, intake_key, reason, json.dumps(dict(detail)), _utc_now()),
            )

    def upsert_finding(
        self,
        *,
        finding_id: str,
        patient_binding_id: str,
        status: str,
        title: str,
        evidence_locator: Mapping[str, Any],
        intake_key: Optional[str],
    ) -> None:
        with self._lock, self._conn() as conn:
            conn.execute(
                """
                INSERT INTO medx_findings (
                    finding_id, patient_binding_id, status, title, evidence_locator_json, intake_key, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(finding_id) DO UPDATE SET
                    status = excluded.status,
                    title = excluded.title,
                    evidence_locator_json = excluded.evidence_locator_json,
                    intake_key = excluded.intake_key,
                    updated_at = excluded.updated_at
                """,
                (
                    finding_id,
                    patient_binding_id,
                    status,
                    title,
                    json.dumps(dict(evidence_locator)),
                    intake_key,
                    _utc_now(),
                ),
            )

    def upsert_obligation(
        self,
        *,
        obligation_id: str,
        patient_binding_id: str,
        status: str,
        title: str,
        intake_key: Optional[str],
    ) -> None:
        with self._lock, self._conn() as conn:
            conn.execute(
                """
                INSERT INTO medx_obligations (
                    obligation_id, patient_binding_id, status, title, intake_key, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(obligation_id) DO UPDATE SET
                    status = excluded.status,
                    title = excluded.title,
                    intake_key = excluded.intake_key,
                    updated_at = excluded.updated_at
                """,
                (obligation_id, patient_binding_id, status, title, intake_key, _utc_now()),
            )

    def add_change_brief(
        self,
        *,
        brief_id: str,
        patient_binding_id: str,
        intake_key: str,
        summary: str,
        detail: Mapping[str, Any],
    ) -> None:
        with self._lock, self._conn() as conn:
            conn.execute(
                """
                INSERT INTO medx_change_briefs (
                    brief_id, patient_binding_id, intake_key, summary, detail_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (brief_id, patient_binding_id, intake_key, summary, json.dumps(dict(detail)), _utc_now()),
            )

    def add_evidence(
        self,
        *,
        evidence_id: str,
        patient_binding_id: str,
        intake_key: str,
        locator: Mapping[str, Any],
        excerpt: str,
        detail: Mapping[str, Any],
    ) -> None:
        with self._lock, self._conn() as conn:
            conn.execute(
                """
                INSERT INTO medx_evidence_items (
                    evidence_id, patient_binding_id, intake_key, locator_json, excerpt, detail_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    evidence_id,
                    patient_binding_id,
                    intake_key,
                    json.dumps(dict(locator)),
                    excerpt,
                    json.dumps(dict(detail)),
                    _utc_now(),
                ),
            )

    def get_finding(self, finding_id: str) -> Optional[Dict[str, Any]]:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM medx_findings WHERE finding_id = ?", (finding_id,)).fetchone()
            return dict(row) if row else None

    def get_obligation(self, obligation_id: str) -> Optional[Dict[str, Any]]:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT * FROM medx_obligations WHERE obligation_id = ?", (obligation_id,)
            ).fetchone()
            return dict(row) if row else None

    def list_workflow_snapshot(self, patient_binding_id: str) -> Dict[str, Any]:
        with self._conn() as conn:
            findings = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM medx_findings WHERE patient_binding_id = ?", (patient_binding_id,)
                ).fetchall()
            ]
            obligations = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM medx_obligations WHERE patient_binding_id = ?", (patient_binding_id,)
                ).fetchall()
            ]
            briefs = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM medx_change_briefs WHERE patient_binding_id = ? ORDER BY created_at",
                    (patient_binding_id,),
                ).fetchall()
            ]
            evidence = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM medx_evidence_items WHERE patient_binding_id = ? ORDER BY created_at",
                    (patient_binding_id,),
                ).fetchall()
            ]
        return {
            "findings": findings,
            "obligations": obligations,
            "change_briefs": briefs,
            "evidence": evidence,
        }


_DEFAULT_STORE: Optional[MedxIntakeStore] = None
_STORE_LOCK = threading.Lock()


def default_intake_db_path() -> str:
    override = (os.environ.get("S3M_MEDX_FHIR_INTAKE_DB") or "").strip()
    if override:
        return override
    return str(Path("data/medical/medx_fhir_intake.db"))


def get_intake_store(*, db_path: Optional[str] = None) -> MedxIntakeStore:
    global _DEFAULT_STORE
    if db_path is not None:
        return MedxIntakeStore(db_path=db_path)
    with _STORE_LOCK:
        if _DEFAULT_STORE is None:
            _DEFAULT_STORE = MedxIntakeStore(db_path=default_intake_db_path())
        return _DEFAULT_STORE


def clear_intake_store_singleton() -> None:
    global _DEFAULT_STORE
    with _STORE_LOCK:
        _DEFAULT_STORE = None


def reset_default_intake_store() -> MedxIntakeStore:
    """Replace the process-global in-memory store with a fresh database."""
    global _DEFAULT_STORE
    with _STORE_LOCK:
        _DEFAULT_STORE = MedxIntakeStore()
        return _DEFAULT_STORE