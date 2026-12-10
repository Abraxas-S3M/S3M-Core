"""SQLite persistence for versioned patient identity mappings (PET profile DB)."""

from __future__ import annotations

import json
import sqlite3
import uuid
from dataclasses import asdict
from datetime import datetime, timezone
from typing import Any, Optional

from src.medical.pet.errors import MedxPetConflictError, MedxPetNotFoundError, MedxPetStaleWriteError
from src.medical.pet.identity_binding.models import (
    IdentityCorrectionReprocessItem,
    PatientIdentityDecision,
    PatientIdentityMappingVersion,
    SourcePatientIdentityKey,
)
from src.medical.pet.store import PatientEvidenceStore


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class PatientIdentityBindingStore:
    """Identity mappings live beside immutable source revisions — corrections never delete history."""

    def __init__(self, evidence_store: PatientEvidenceStore) -> None:
        self._pet = evidence_store

    @property
    def _conn(self) -> sqlite3.Connection:
        return self._pet.connection

    @property
    def _lock(self):
        return self._pet.lock

    def ensure_identity_key(self, key: SourcePatientIdentityKey) -> int:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT identity_key_id FROM patient_source_identity_keys
                WHERE tenant_id=? AND assigning_authority=? AND source_namespace=? AND source_identifier=?;
                """,
                (key.tenant_id, key.assigning_authority, key.source_namespace, key.source_identifier),
            ).fetchone()
            if row:
                return int(row["identity_key_id"])
            cur = self._conn.execute(
                """
                INSERT INTO patient_source_identity_keys
                (tenant_id, assigning_authority, source_namespace, source_identifier, created_at)
                VALUES (?, ?, ?, ?, ?);
                """,
                (
                    key.tenant_id,
                    key.assigning_authority,
                    key.source_namespace,
                    key.source_identifier,
                    _utc_now(),
                ),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def get_identity_key(self, key: SourcePatientIdentityKey) -> Optional[int]:
        row = self._conn.execute(
            """
            SELECT identity_key_id FROM patient_source_identity_keys
            WHERE tenant_id=? AND assigning_authority=? AND source_namespace=? AND source_identifier=?;
            """,
            (key.tenant_id, key.assigning_authority, key.source_namespace, key.source_identifier),
        ).fetchone()
        return int(row["identity_key_id"]) if row else None

    def next_mapping_version_number(self, identity_key_id: int) -> int:
        row = self._conn.execute(
            """
            SELECT COALESCE(MAX(version), 0) AS m FROM patient_identity_mapping_versions
            WHERE identity_key_id=?;
            """,
            (identity_key_id,),
        ).fetchone()
        return int(row["m"]) + 1

    def insert_mapping_version(
        self,
        *,
        identity_key_id: int,
        key: SourcePatientIdentityKey,
        internal_patient_id: str,
        evidence: dict[str, Any],
        effective_time: str,
        status: str,
        prior_mapping_version_id: Optional[str] = None,
    ) -> PatientIdentityMappingVersion:
        version = self.next_mapping_version_number(identity_key_id)
        mapping_version_id = str(uuid.uuid4())
        recorded = _utc_now()
        evidence_json = json.dumps(evidence, ensure_ascii=True, sort_keys=True)
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO patient_identity_mapping_versions (
                    mapping_version_id, identity_key_id, tenant_id, assigning_authority,
                    source_namespace, source_identifier, internal_patient_id, evidence_json,
                    effective_time, recorded_time, version, status, prior_mapping_version_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    mapping_version_id,
                    identity_key_id,
                    key.tenant_id,
                    key.assigning_authority,
                    key.source_namespace,
                    key.source_identifier,
                    internal_patient_id,
                    evidence_json,
                    effective_time,
                    recorded,
                    version,
                    status,
                    prior_mapping_version_id,
                ),
            )
            self._upsert_current_locked(
                identity_key_id=identity_key_id,
                mapping_version_id=mapping_version_id,
                display_status=status,
            )
            self._conn.commit()
        return PatientIdentityMappingVersion(
            mapping_version_id=mapping_version_id,
            identity_key_id=identity_key_id,
            tenant_id=key.tenant_id,
            assigning_authority=key.assigning_authority,
            source_namespace=key.source_namespace,
            source_identifier=key.source_identifier,
            internal_patient_id=internal_patient_id,
            evidence=evidence,
            effective_time=effective_time,
            recorded_time=recorded,
            version=version,
            status=status,  # type: ignore[arg-type]
            prior_mapping_version_id=prior_mapping_version_id,
        )

    def _upsert_current_locked(
        self, *, identity_key_id: int, mapping_version_id: str, display_status: str
    ) -> None:
        self._conn.execute(
            """
            INSERT INTO patient_identity_current (identity_key_id, current_mapping_version_id, display_status, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(identity_key_id) DO UPDATE SET
                current_mapping_version_id=excluded.current_mapping_version_id,
                display_status=excluded.display_status,
                updated_at=excluded.updated_at;
            """,
            (identity_key_id, mapping_version_id, display_status, _utc_now()),
        )

    def get_mapping_version(self, mapping_version_id: str) -> PatientIdentityMappingVersion:
        row = self._conn.execute(
            "SELECT * FROM patient_identity_mapping_versions WHERE mapping_version_id=?;",
            (mapping_version_id,),
        ).fetchone()
        if not row:
            raise MedxPetNotFoundError(f"mapping version {mapping_version_id!r} not found")
        return self._row_to_mapping(row)

    def get_current_mapping_for_key(
        self, identity_key_id: int
    ) -> Optional[PatientIdentityMappingVersion]:
        row = self._conn.execute(
            """
            SELECT v.* FROM patient_identity_current c
            JOIN patient_identity_mapping_versions v ON v.mapping_version_id = c.current_mapping_version_id
            WHERE c.identity_key_id=?;
            """,
            (identity_key_id,),
        ).fetchone()
        return self._row_to_mapping(row) if row else None

    def resolve_confirmed_internal_patient(self, key: SourcePatientIdentityKey) -> Optional[str]:
        kid = self.get_identity_key(key)
        if kid is None:
            return None
        current = self.get_current_mapping_for_key(kid)
        if current is None or current.status != "confirmed":
            return None
        return current.internal_patient_id

    def list_mapping_history(self, identity_key_id: int) -> list[PatientIdentityMappingVersion]:
        rows = self._conn.execute(
            """
            SELECT * FROM patient_identity_mapping_versions
            WHERE identity_key_id=? ORDER BY version ASC;
            """,
            (identity_key_id,),
        ).fetchall()
        return [self._row_to_mapping(r) for r in rows]

    def insert_decision(self, decision: PatientIdentityDecision) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO patient_identity_decisions (
                    decision_id, mapping_version_id, tenant_id, action, reviewer_id, reason_code,
                    expected_version, recorded_at, correction_internal_patient_id, new_mapping_version_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    decision.decision_id,
                    decision.mapping_version_id,
                    decision.tenant_id,
                    decision.action,
                    decision.reviewer_id,
                    decision.reason_code,
                    decision.expected_version,
                    decision.recorded_at,
                    decision.correction_internal_patient_id,
                    decision.new_mapping_version_id,
                ),
            )
            self._conn.commit()

    def decisions_for_mapping(self, mapping_version_id: str) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            """
            SELECT d.* FROM patient_identity_decisions d
            WHERE d.mapping_version_id=? ORDER BY d.recorded_at ASC;
            """,
            (mapping_version_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def list_decisions_for_key(self, identity_key_id: int) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            """
            SELECT d.* FROM patient_identity_decisions d
            JOIN patient_identity_mapping_versions v ON v.mapping_version_id = d.mapping_version_id
            WHERE v.identity_key_id=? ORDER BY d.recorded_at ASC;
            """,
            (identity_key_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def update_mapping_status(self, mapping_version_id: str, status: str) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE patient_identity_mapping_versions SET status=? WHERE mapping_version_id=?;",
                (status, mapping_version_id),
            )
            row = self._conn.execute(
                "SELECT identity_key_id FROM patient_identity_mapping_versions WHERE mapping_version_id=?;",
                (mapping_version_id,),
            ).fetchone()
            if row:
                self._upsert_current_locked(
                    identity_key_id=int(row["identity_key_id"]),
                    mapping_version_id=mapping_version_id,
                    display_status=status,
                )
            self._conn.commit()

    def record_conflict(
        self,
        *,
        identity_key_id: int,
        existing_mapping_version_id: Optional[str],
        attempted_internal_patient_id: str,
        evidence_intake_id: str,
    ) -> int:
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO patient_identity_conflicts (
                    identity_key_id, existing_mapping_version_id, attempted_internal_patient_id,
                    evidence_intake_id, state, recorded_at
                ) VALUES (?, ?, ?, ?, 'open', ?);
                """,
                (
                    identity_key_id,
                    existing_mapping_version_id,
                    attempted_internal_patient_id,
                    evidence_intake_id,
                    _utc_now(),
                ),
            )
            if existing_mapping_version_id:
                self._upsert_current_locked(
                    identity_key_id=identity_key_id,
                    mapping_version_id=existing_mapping_version_id,
                    display_status="ambiguous",
                )
            self._conn.commit()
            return int(cur.lastrowid)

    def resolve_conflict(self, conflict_id: int, decision_id: str) -> None:
        with self._lock:
            self._conn.execute(
                """
                UPDATE patient_identity_conflicts
                SET state='resolved', resolved_at=?, resolution_decision_id=?
                WHERE conflict_id=?;
                """,
                (_utc_now(), decision_id, conflict_id),
            )
            self._conn.commit()

    def queue_intake_evidence(
        self,
        *,
        tenant_id: str,
        payload: dict[str, Any],
        scope_state: str,
        identity_key_id: Optional[int] = None,
        intake_key: Optional[str] = None,
        source_adapter_id: Optional[str] = None,
    ) -> str:
        evidence_intake_id = str(uuid.uuid4())
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO identity_intake_evidence (
                    evidence_intake_id, tenant_id, identity_key_id, scope_state,
                    payload_json, intake_key, source_adapter_id, recorded_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    evidence_intake_id,
                    tenant_id,
                    identity_key_id,
                    scope_state,
                    json.dumps(payload, ensure_ascii=True, sort_keys=True),
                    intake_key,
                    source_adapter_id,
                    _utc_now(),
                ),
            )
            self._conn.commit()
        return evidence_intake_id

    def get_intake_evidence(self, evidence_intake_id: str) -> dict[str, Any]:
        row = self._conn.execute(
            "SELECT * FROM identity_intake_evidence WHERE evidence_intake_id=?;",
            (evidence_intake_id,),
        ).fetchone()
        if not row:
            raise MedxPetNotFoundError(f"intake evidence {evidence_intake_id!r} not found")
        out = dict(row)
        out["payload"] = json.loads(str(row["payload_json"]))
        return out

    def establish_intake_scope(self, evidence_intake_id: str, identity_key_id: int) -> None:
        with self._lock:
            self._conn.execute(
                """
                UPDATE identity_intake_evidence
                SET scope_state='established', identity_key_id=?
                WHERE evidence_intake_id=?;
                """,
                (identity_key_id, evidence_intake_id),
            )
            self._conn.commit()

    def list_restricted_intake(self, tenant_id: str) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            """
            SELECT * FROM identity_intake_evidence
            WHERE tenant_id=? AND scope_state='restricted' ORDER BY recorded_at ASC;
            """,
            (tenant_id,),
        ).fetchall()
        out: list[dict[str, Any]] = []
        for row in rows:
            d = dict(row)
            d["payload"] = json.loads(str(row["payload_json"]))
            out.append(d)
        return out

    def enqueue_reprocess(self, item: IdentityCorrectionReprocessItem) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO identity_correction_reprocess (
                    reprocess_id, decision_id, object_type, object_id, patient_id,
                    state, recorded_at, completed_at, summary
                ) VALUES (?, ?, ?, ?, ?, ?, ?, NULL, ?);
                """,
                (
                    item.reprocess_id,
                    item.decision_id,
                    item.object_type,
                    item.object_id,
                    item.patient_id,
                    item.state,
                    item.recorded_at,
                    item.summary,
                ),
            )
            self._conn.commit()

    def list_reprocess_for_patient(
        self, patient_id: str, *, states: Optional[tuple[str, ...]] = None
    ) -> list[IdentityCorrectionReprocessItem]:
        if states:
            placeholders = ",".join("?" for _ in states)
            rows = self._conn.execute(
                f"""
                SELECT * FROM identity_correction_reprocess
                WHERE patient_id=? AND state IN ({placeholders}) ORDER BY recorded_at ASC;
                """,
                (patient_id, *states),
            ).fetchall()
        else:
            rows = self._conn.execute(
                """
                SELECT * FROM identity_correction_reprocess
                WHERE patient_id=? ORDER BY recorded_at ASC;
                """,
                (patient_id,),
            ).fetchall()
        return [
            IdentityCorrectionReprocessItem(
                reprocess_id=str(r["reprocess_id"]),
                decision_id=str(r["decision_id"]),
                object_type=r["object_type"],  # type: ignore[arg-type]
                object_id=str(r["object_id"]),
                patient_id=str(r["patient_id"]),
                state=r["state"],  # type: ignore[arg-type]
                recorded_at=str(r["recorded_at"]),
                summary=str(r["summary"] or ""),
            )
            for r in rows
        ]

    def advance_reprocess(
        self, reprocess_id: str, *, state: str, complete: bool = False
    ) -> None:
        with self._lock:
            completed = _utc_now() if complete else None
            self._conn.execute(
                """
                UPDATE identity_correction_reprocess
                SET state=?, completed_at=COALESCE(?, completed_at)
                WHERE reprocess_id=?;
                """,
                (state, completed, reprocess_id),
            )
            self._conn.commit()

    def bindings_for_internal_patient(
        self, tenant_id: str, internal_patient_id: str, *, status: Optional[str] = "confirmed"
    ) -> list[PatientIdentityMappingVersion]:
        if status:
            rows = self._conn.execute(
                """
                SELECT v.* FROM patient_identity_mapping_versions v
                JOIN patient_identity_current c ON c.identity_key_id = v.identity_key_id
                WHERE v.tenant_id=? AND v.internal_patient_id=? AND c.display_status=?
                ORDER BY v.recorded_time ASC;
                """,
                (tenant_id, internal_patient_id, status),
            ).fetchall()
        else:
            rows = self._conn.execute(
                """
                SELECT v.* FROM patient_identity_mapping_versions v
                WHERE v.tenant_id=? AND v.internal_patient_id=?
                ORDER BY v.recorded_time ASC;
                """,
                (tenant_id, internal_patient_id),
            ).fetchall()
        return [self._row_to_mapping(r) for r in rows]

    def open_conflicts_for_key(self, identity_key_id: int) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            """
            SELECT * FROM patient_identity_conflicts
            WHERE identity_key_id=? AND state='open' ORDER BY recorded_at ASC;
            """,
            (identity_key_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    @staticmethod
    def _row_to_mapping(row: sqlite3.Row) -> PatientIdentityMappingVersion:
        evidence = json.loads(str(row["evidence_json"]))
        return PatientIdentityMappingVersion(
            mapping_version_id=str(row["mapping_version_id"]),
            identity_key_id=int(row["identity_key_id"]),
            tenant_id=str(row["tenant_id"]),
            assigning_authority=str(row["assigning_authority"]),
            source_namespace=str(row["source_namespace"]),
            source_identifier=str(row["source_identifier"]),
            internal_patient_id=str(row["internal_patient_id"]),
            evidence=evidence,
            effective_time=str(row["effective_time"]),
            recorded_time=str(row["recorded_time"]),
            version=int(row["version"]),
            status=str(row["status"]),  # type: ignore[arg-type]
            prior_mapping_version_id=row["prior_mapping_version_id"],
        )

    def verify_expected_version(self, mapping_version_id: str, expected_version: int) -> None:
        row = self._conn.execute(
            "SELECT version FROM patient_identity_mapping_versions WHERE mapping_version_id=?;",
            (mapping_version_id,),
        ).fetchone()
        if not row:
            raise MedxPetNotFoundError("mapping version not found")
        if int(row["version"]) != expected_version:
            raise MedxPetStaleWriteError(
                f"expected mapping version {expected_version}, found {int(row['version'])}"
            )

    def try_acquire_decision_lock(self, mapping_version_id: str) -> bool:
        """Coarse optimistic lock: only one in-flight decision per mapping version row."""
        with self._lock:
            try:
                self._conn.execute("BEGIN IMMEDIATE;")
                row = self._conn.execute(
                    """
                    SELECT status FROM patient_identity_mapping_versions WHERE mapping_version_id=?;
                    """,
                    (mapping_version_id,),
                ).fetchone()
                if not row:
                    self._conn.execute("ROLLBACK;")
                    return False
                if str(row["status"]) not in ("pending", "confirmed", "ambiguous"):
                    self._conn.execute("ROLLBACK;")
                    return False
                self._conn.commit()
                return True
            except sqlite3.OperationalError:
                self._conn.execute("ROLLBACK;")
                raise MedxPetConflictError("identity decision lock contention") from None