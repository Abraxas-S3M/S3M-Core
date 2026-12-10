"""SQLite persistence for derived terminology fields and mapping activations."""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

from src.medical.fhir.terminology.models import DerivedFieldRepresentation, ReleaseReviewState


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def default_terminology_db_path() -> str:
    return os.environ.get("S3M_MEDX_TERMINOLOGY_DB") or os.environ.get(
        "S3M_MEDX_FHIR_INTAKE_DB", "data/medical/pilot/medx_fhir_intake.db"
    )


class TerminologyMappingStore:
    def __init__(self, db_path: Optional[str] = None) -> None:
        self.db_path = db_path or default_terminology_db_path()
        self._lock = threading.Lock()
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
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
                CREATE TABLE IF NOT EXISTS terminology_mapping_release (
                    release_id TEXT PRIMARY KEY,
                    release_version TEXT NOT NULL,
                    effective_date TEXT NOT NULL,
                    review_state TEXT NOT NULL,
                    registry_digest_sha256 TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    registered_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS terminology_derived_field (
                    derived_id TEXT PRIMARY KEY,
                    revision_key TEXT NOT NULL,
                    resource_type TEXT NOT NULL,
                    patient_binding_id TEXT NOT NULL,
                    site_id TEXT NOT NULL,
                    mapping_release_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    comparable_group_key TEXT,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE(revision_key, mapping_release_id)
                );

                CREATE INDEX IF NOT EXISTS idx_term_derived_patient_release
                    ON terminology_derived_field(patient_binding_id, mapping_release_id);

                CREATE TABLE IF NOT EXISTS terminology_activation (
                    activation_id TEXT PRIMARY KEY,
                    release_id TEXT NOT NULL,
                    profile_id TEXT NOT NULL,
                    scope_json TEXT NOT NULL,
                    approved_by TEXT NOT NULL,
                    activated_at TEXT NOT NULL,
                    prior_release_id TEXT,
                    dry_run_digest TEXT
                );

                CREATE TABLE IF NOT EXISTS terminology_preserved_computation (
                    record_id TEXT PRIMARY KEY,
                    computation_kind TEXT NOT NULL,
                    patient_id TEXT NOT NULL,
                    mapping_release_id TEXT NOT NULL,
                    content_hash TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )

    def register_release(self, release_payload: Dict[str, Any]) -> None:
        now = _utc_now()
        with self._lock, self._conn() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO terminology_mapping_release
                (release_id, release_version, effective_date, review_state,
                 registry_digest_sha256, payload_json, registered_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    release_payload["release_id"],
                    release_payload["release_version"],
                    release_payload["effective_date"],
                    release_payload["review_state"],
                    release_payload["registry_digest_sha256"],
                    json.dumps(release_payload, sort_keys=True),
                    now,
                ),
            )

    def upsert_derived(self, derived: DerivedFieldRepresentation) -> None:
        now = _utc_now()
        with self._lock, self._conn() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO terminology_derived_field
                (derived_id, revision_key, resource_type, patient_binding_id, site_id,
                 mapping_release_id, status, comparable_group_key, payload_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    derived.derived_id,
                    derived.revision_key,
                    derived.resource_type,
                    derived.patient_binding_id,
                    derived.site_id,
                    derived.mapping_release_id,
                    derived.status,
                    derived.comparable_group_key,
                    json.dumps(derived.to_dict(), sort_keys=True),
                    now,
                ),
            )

    def list_derived_for_release(self, release_id: str, *, patient_id: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._conn() as conn:
            if patient_id:
                rows = conn.execute(
                    """
                    SELECT payload_json FROM terminology_derived_field
                    WHERE mapping_release_id = ? AND patient_binding_id = ?
                    ORDER BY created_at
                    """,
                    (release_id, patient_id),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT payload_json FROM terminology_derived_field
                    WHERE mapping_release_id = ?
                    ORDER BY created_at
                    """,
                    (release_id,),
                ).fetchall()
        return [json.loads(r["payload_json"]) for r in rows]

    def active_release_id(self, profile_id: str) -> Optional[str]:
        with self._conn() as conn:
            row = conn.execute(
                """
                SELECT release_id FROM terminology_activation
                WHERE profile_id = ?
                ORDER BY rowid DESC LIMIT 1
                """,
                (profile_id,),
            ).fetchone()
        return str(row["release_id"]) if row else None

    def record_activation(
        self,
        *,
        activation_id: str,
        release_id: str,
        profile_id: str,
        scope: Dict[str, Any],
        approved_by: str,
        prior_release_id: Optional[str],
        dry_run_digest: Optional[str],
    ) -> None:
        now = _utc_now()
        with self._lock, self._conn() as conn:
            conn.execute(
                """
                INSERT INTO terminology_activation
                (activation_id, release_id, profile_id, scope_json, approved_by,
                 activated_at, prior_release_id, dry_run_digest)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    activation_id,
                    release_id,
                    profile_id,
                    json.dumps(scope, sort_keys=True),
                    approved_by,
                    now,
                    prior_release_id,
                    dry_run_digest,
                ),
            )
            conn.execute(
                """
                UPDATE terminology_mapping_release SET review_state = ?
                WHERE release_id = ? AND review_state != ?
                """,
                (ReleaseReviewState.ACTIVE.value, release_id, ReleaseReviewState.SUPERSEDED.value),
            )
            if prior_release_id:
                conn.execute(
                    """
                    UPDATE terminology_mapping_release SET review_state = ?
                    WHERE release_id = ?
                    """,
                    (ReleaseReviewState.SUPERSEDED.value, prior_release_id),
                )

    def preserve_computation(
        self,
        *,
        record_id: str,
        computation_kind: str,
        patient_id: str,
        mapping_release_id: str,
        content_hash: str,
        payload: Dict[str, Any],
    ) -> None:
        now = _utc_now()
        with self._lock, self._conn() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO terminology_preserved_computation
                (record_id, computation_kind, patient_id, mapping_release_id,
                 content_hash, payload_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record_id,
                    computation_kind,
                    patient_id,
                    mapping_release_id,
                    content_hash,
                    json.dumps(payload, sort_keys=True),
                    now,
                ),
            )

    def get_preserved_computation(
        self, *, patient_id: str, mapping_release_id: str, computation_kind: str, content_hash: str
    ) -> Optional[Dict[str, Any]]:
        with self._conn() as conn:
            row = conn.execute(
                """
                SELECT payload_json FROM terminology_preserved_computation
                WHERE patient_id = ? AND mapping_release_id = ? AND computation_kind = ? AND content_hash = ?
                """,
                (patient_id, mapping_release_id, computation_kind, content_hash),
            ).fetchone()
        return json.loads(row["payload_json"]) if row else None

    def reset(self) -> None:
        with self._lock, self._conn() as conn:
            for table in (
                "terminology_preserved_computation",
                "terminology_activation",
                "terminology_derived_field",
                "terminology_mapping_release",
            ):
                conn.execute(f"DELETE FROM {table}")


_STORE_SINGLETON: Optional[TerminologyMappingStore] = None


def get_terminology_store() -> TerminologyMappingStore:
    global _STORE_SINGLETON
    if _STORE_SINGLETON is None:
        _STORE_SINGLETON = TerminologyMappingStore()
    return _STORE_SINGLETON


def clear_terminology_store_singleton() -> None:
    global _STORE_SINGLETON
    _STORE_SINGLETON = None