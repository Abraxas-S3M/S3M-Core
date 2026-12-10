"""Grant revision store and authorization decision audit trail."""

from __future__ import annotations

import json
import sqlite3
import uuid
from typing import List, Optional

from src.medical.access_lifecycle.db import get_access_lifecycle_connection
from src.medical.access_lifecycle.models import (
    AccessAuthorizationDecision,
    GrantKind,
    GrantStatus,
    MedxAccessGrantRevision,
)


class MedxAccessGrantRepository:
    def __init__(self, conn: sqlite3.Connection | None = None) -> None:
        self._conn = conn or get_access_lifecycle_connection()

    def append_revision(self, grant: MedxAccessGrantRevision) -> None:
        self._conn.execute(
            """
            INSERT INTO medx_access_grant_revision (
                grant_id, revision, grant_kind, tenant_id, site_id, subject_actor_id,
                patient_scope_json, source_categories_json, allowed_purpose,
                permitted_actions_json, issuer_actor_id, effective_from, effective_until,
                status, decision_basis_json, recorded_at, supersedes_revision
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                grant.grant_id,
                grant.revision,
                grant.grant_kind.value,
                grant.tenant_id,
                grant.site_id,
                grant.subject_actor_id,
                json.dumps(sorted(grant.patient_scope)),
                json.dumps(sorted(grant.source_categories)),
                grant.allowed_purpose,
                json.dumps(sorted(grant.permitted_actions)),
                grant.issuer_actor_id,
                grant.effective_from,
                grant.effective_until,
                grant.status.value,
                json.dumps(grant.decision_basis, sort_keys=True),
                grant.recorded_at,
                grant.supersedes_revision,
            ),
        )
        self._conn.commit()

    def get_revision(self, grant_id: str, revision: int) -> Optional[MedxAccessGrantRevision]:
        row = self._conn.execute(
            "SELECT * FROM medx_access_grant_revision WHERE grant_id=? AND revision=?;",
            (grant_id, revision),
        ).fetchone()
        return _row_to_grant(row) if row else None

    def latest_revision(self, grant_id: str) -> Optional[MedxAccessGrantRevision]:
        row = self._conn.execute(
            """
            SELECT * FROM medx_access_grant_revision
            WHERE grant_id=? ORDER BY revision DESC LIMIT 1;
            """,
            (grant_id,),
        ).fetchone()
        return _row_to_grant(row) if row else None

    def list_subject_grants(
        self, *, tenant_id: str, subject_actor_id: str
    ) -> List[MedxAccessGrantRevision]:
        rows = self._conn.execute(
            """
            SELECT g.* FROM medx_access_grant_revision g
            INNER JOIN (
                SELECT grant_id, MAX(revision) AS max_rev
                FROM medx_access_grant_revision
                WHERE tenant_id=? AND subject_actor_id=?
                GROUP BY grant_id
            ) head ON g.grant_id=head.grant_id AND g.revision=head.max_rev
            WHERE g.tenant_id=? AND g.subject_actor_id=?
            ORDER BY g.grant_id;
            """,
            (tenant_id, subject_actor_id, tenant_id, subject_actor_id),
        ).fetchall()
        return [_row_to_grant(r) for r in rows]

    def list_site_grants(self, *, tenant_id: str, site_id: str) -> List[MedxAccessGrantRevision]:
        rows = self._conn.execute(
            """
            SELECT g.* FROM medx_access_grant_revision g
            INNER JOIN (
                SELECT grant_id, MAX(revision) AS max_rev
                FROM medx_access_grant_revision
                WHERE tenant_id=? AND site_id=?
                GROUP BY grant_id
            ) head ON g.grant_id=head.grant_id AND g.revision=head.max_rev
            WHERE g.tenant_id=? AND g.site_id=?
            ORDER BY g.grant_kind, g.grant_id;
            """,
            (tenant_id, site_id, tenant_id, site_id),
        ).fetchall()
        return [_row_to_grant(r) for r in rows]

    def record_decision(self, decision: AccessAuthorizationDecision, *, tenant_id: str) -> str:
        decision_id = str(uuid.uuid4())
        self._conn.execute(
            """
            INSERT INTO medx_access_decision (
                decision_id, grant_id, grant_revision, tenant_id, actor_id, surface,
                allowed, reason_codes_json, decision_basis_json, evaluated_at, policy_version
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                decision_id,
                decision.grant_id,
                decision.grant_revision,
                tenant_id,
                decision.actor_id,
                decision.surface.value,
                1 if decision.allowed else 0,
                json.dumps(decision.reason_codes),
                json.dumps(decision.decision_basis, sort_keys=True),
                decision.evaluated_at,
                decision.policy_version,
            ),
        )
        self._conn.commit()
        return decision_id

    def recent_decisions(self, *, tenant_id: str, limit: int = 20) -> List[dict]:
        rows = self._conn.execute(
            """
            SELECT decision_id, grant_id, grant_revision, actor_id, surface, allowed,
                   reason_codes_json, evaluated_at, policy_version
            FROM medx_access_decision
            WHERE tenant_id=?
            ORDER BY evaluated_at DESC
            LIMIT ?;
            """,
            (tenant_id, limit),
        ).fetchall()
        out: List[dict] = []
        for row in rows:
            out.append(
                {
                    "decision_id": row["decision_id"],
                    "grant_id": row["grant_id"],
                    "grant_revision": row["grant_revision"],
                    "actor_id": row["actor_id"],
                    "surface": row["surface"],
                    "allowed": bool(row["allowed"]),
                    "reason_codes": json.loads(row["reason_codes_json"] or "[]"),
                    "evaluated_at": row["evaluated_at"],
                    "policy_version": row["policy_version"],
                }
            )
        return out


def _row_to_grant(row: sqlite3.Row) -> MedxAccessGrantRevision:
    return MedxAccessGrantRevision(
        grant_id=str(row["grant_id"]),
        revision=int(row["revision"]),
        grant_kind=GrantKind(str(row["grant_kind"])),
        tenant_id=str(row["tenant_id"]),
        site_id=str(row["site_id"]),
        subject_actor_id=str(row["subject_actor_id"]),
        patient_scope=frozenset(json.loads(row["patient_scope_json"] or "[]")),
        source_categories=frozenset(json.loads(row["source_categories_json"] or "[]")),
        allowed_purpose=str(row["allowed_purpose"]),
        permitted_actions=frozenset(json.loads(row["permitted_actions_json"] or "[]")),
        issuer_actor_id=str(row["issuer_actor_id"]),
        effective_from=str(row["effective_from"]),
        effective_until=row["effective_until"],
        status=GrantStatus(str(row["status"])),
        decision_basis=json.loads(row["decision_basis_json"] or "{}"),
        recorded_at=str(row["recorded_at"]),
        supersedes_revision=row["supersedes_revision"],
    )