"""SQLite persistence for patient consent grants and permit access log."""

from __future__ import annotations

import json
import sqlite3
import uuid
from typing import List, Optional

from src.medical.access_lifecycle.consent_models import (
    ConsentAccessLogEntry,
    ConsentGrant,
    ConsentGrantStatus,
    ConsentGranteeType,
    consent_categories_list,
    consent_purposes_list,
)
from src.medical.access_lifecycle.db import get_access_lifecycle_connection


class MedxConsentGrantRepository:
    def __init__(self, conn: sqlite3.Connection | None = None) -> None:
        self._conn = conn or get_access_lifecycle_connection()

    def save_grant(self, grant: ConsentGrant) -> None:
        self._conn.execute(
            """
            INSERT OR REPLACE INTO medx_patient_consent_grant (
                grant_id, patient_ref, grantee_type, grantee_ref,
                categories_json, purposes_json, valid_from, valid_to,
                status, revoked_at, recorded_at, issuer_patient_actor_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                grant.grant_id,
                grant.patient_ref,
                grant.grantee_type.value,
                grant.grantee_ref,
                json.dumps(sorted(grant.categories)),
                json.dumps(sorted(grant.purposes)),
                grant.valid_from,
                grant.valid_to,
                grant.status.value,
                grant.revoked_at,
                grant.recorded_at,
                grant.issuer_patient_actor_id,
            ),
        )
        self._conn.commit()

    def get_grant(self, grant_id: str) -> Optional[ConsentGrant]:
        row = self._conn.execute(
            "SELECT * FROM medx_patient_consent_grant WHERE grant_id=?;",
            (grant_id,),
        ).fetchone()
        return _row_to_grant(row) if row else None

    def list_patient_grants(self, patient_ref: str) -> List[ConsentGrant]:
        rows = self._conn.execute(
            """
            SELECT * FROM medx_patient_consent_grant
            WHERE patient_ref=?
            ORDER BY recorded_at DESC;
            """,
            (patient_ref,),
        ).fetchall()
        return [_row_to_grant(r) for r in rows]

    def list_active_grants_for_accessor(
        self, *, patient_ref: str, accessor_actor_id: str
    ) -> List[ConsentGrant]:
        rows = self._conn.execute(
            """
            SELECT * FROM medx_patient_consent_grant
            WHERE patient_ref=? AND grantee_ref=? AND status=?;
            """,
            (patient_ref, accessor_actor_id, ConsentGrantStatus.ACTIVE.value),
        ).fetchall()
        return [_row_to_grant(r) for r in rows]

    def append_access_log(self, entry: ConsentAccessLogEntry) -> None:
        self._conn.execute(
            """
            INSERT INTO medx_consent_access_log (
                entry_id, patient_ref, accessor_actor_id, category, purpose,
                grant_id, occurred_at, reason
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                entry.entry_id,
                entry.patient_ref,
                entry.accessor_actor_id,
                entry.category,
                entry.purpose,
                entry.grant_id,
                entry.occurred_at,
                entry.reason,
            ),
        )
        self._conn.commit()

    def list_access_log(self, patient_ref: str, *, limit: int = 50) -> List[ConsentAccessLogEntry]:
        rows = self._conn.execute(
            """
            SELECT * FROM medx_consent_access_log
            WHERE patient_ref=?
            ORDER BY occurred_at DESC
            LIMIT ?;
            """,
            (patient_ref, limit),
        ).fetchall()
        out: List[ConsentAccessLogEntry] = []
        for row in rows:
            out.append(
                ConsentAccessLogEntry(
                    entry_id=str(row["entry_id"]),
                    patient_ref=str(row["patient_ref"]),
                    accessor_actor_id=str(row["accessor_actor_id"]),
                    category=str(row["category"]),
                    purpose=str(row["purpose"]),
                    grant_id=row["grant_id"],
                    occurred_at=str(row["occurred_at"]),
                    reason=str(row["reason"] or "permitted_access"),
                )
            )
        return out


def _row_to_grant(row: sqlite3.Row) -> ConsentGrant:
    return ConsentGrant(
        grant_id=str(row["grant_id"]),
        patient_ref=str(row["patient_ref"]),
        grantee_type=ConsentGranteeType(str(row["grantee_type"])),
        grantee_ref=str(row["grantee_ref"]),
        categories=consent_categories_list(json.loads(row["categories_json"] or "[]")),
        purposes=consent_purposes_list(json.loads(row["purposes_json"] or "[]")),
        valid_from=str(row["valid_from"]),
        valid_to=row["valid_to"],
        status=ConsentGrantStatus(str(row["status"])),
        revoked_at=row["revoked_at"],
        recorded_at=str(row["recorded_at"]),
        issuer_patient_actor_id=str(row["issuer_patient_actor_id"] or ""),
    )


def new_log_entry(
    *,
    patient_ref: str,
    accessor_actor_id: str,
    category: str,
    purpose: str,
    grant_id: Optional[str],
    occurred_at: str,
) -> ConsentAccessLogEntry:
    return ConsentAccessLogEntry(
        entry_id=str(uuid.uuid4()),
        patient_ref=patient_ref,
        accessor_actor_id=accessor_actor_id,
        category=category,
        purpose=purpose,
        grant_id=grant_id,
        occurred_at=occurred_at,
    )
