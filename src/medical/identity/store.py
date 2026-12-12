"""SQLite persistence for identity sessions, SCIM users, break-glass, and review queues."""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

_STORE_LOCK = threading.RLock()


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


@dataclass(frozen=True)
class MedxIdentitySession:
    session_id: str
    auth_source: str
    subject: str
    tenant_id: str
    actor_id: str
    claims_json: str
    mfa_satisfied: bool
    created_at: str
    absolute_expires_at: str
    idle_expires_at: str


@dataclass(frozen=True)
class BreakGlassGrant:
    grant_id: str
    tenant_id: str
    actor_id: str
    patient_id: str
    reason: str
    created_at: str
    expires_at: str
    review_status: str


@dataclass(frozen=True)
class ScimUserRecord:
    user_id: str
    external_id: str
    user_name: str
    active: bool
    tenant_id: str
    last_active_at: str
    groups_json: str


class IdentityStore:
    def __init__(self, db_path: str | None = None) -> None:
        override = (os.environ.get("S3M_MEDX_IDENTITY_DB") or "").strip()
        path = Path(db_path or override or "data/medical/identity/store.db")
        path.parent.mkdir(parents=True, exist_ok=True)
        self._path = str(path)
        self._init_schema()

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        with _STORE_LOCK:
            conn = sqlite3.connect(self._path, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            try:
                yield conn
                conn.commit()
            finally:
                conn.close()

    def _init_schema(self) -> None:
        with self._conn() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS identity_sessions (
                    session_id TEXT PRIMARY KEY,
                    auth_source TEXT NOT NULL,
                    subject TEXT NOT NULL,
                    tenant_id TEXT NOT NULL,
                    actor_id TEXT NOT NULL,
                    claims_json TEXT NOT NULL,
                    mfa_satisfied INTEGER NOT NULL,
                    created_at TEXT NOT NULL,
                    absolute_expires_at TEXT NOT NULL,
                    idle_expires_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS break_glass_grants (
                    grant_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    actor_id TEXT NOT NULL,
                    patient_id TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    review_status TEXT NOT NULL DEFAULT 'pending'
                );
                CREATE TABLE IF NOT EXISTS break_glass_review_queue (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    grant_id TEXT NOT NULL,
                    queued_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS scim_users (
                    user_id TEXT PRIMARY KEY,
                    external_id TEXT NOT NULL,
                    user_name TEXT NOT NULL,
                    active INTEGER NOT NULL,
                    tenant_id TEXT NOT NULL,
                    last_active_at TEXT NOT NULL,
                    groups_json TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS scim_groups (
                    group_id TEXT PRIMARY KEY,
                    display_name TEXT NOT NULL,
                    members_json TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS oidc_pkce_state (
                    state TEXT PRIMARY KEY,
                    code_verifier TEXT NOT NULL,
                    nonce TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )

    def create_session(
        self,
        *,
        auth_source: str,
        subject: str,
        tenant_id: str,
        actor_id: str,
        claims: Dict[str, Any],
        mfa_satisfied: bool,
        idle_minutes: int,
        absolute_hours: int,
    ) -> MedxIdentitySession:
        now = _utc_now()
        session_id = uuid.uuid4().hex
        record = MedxIdentitySession(
            session_id=session_id,
            auth_source=auth_source,
            subject=subject,
            tenant_id=tenant_id,
            actor_id=actor_id,
            claims_json=json.dumps(claims, sort_keys=True, default=str),
            mfa_satisfied=mfa_satisfied,
            created_at=_iso(now),
            absolute_expires_at=_iso(now + timedelta(hours=absolute_hours)),
            idle_expires_at=_iso(now + timedelta(minutes=idle_minutes)),
        )
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO identity_sessions
                (session_id, auth_source, subject, tenant_id, actor_id, claims_json,
                 mfa_satisfied, created_at, absolute_expires_at, idle_expires_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.session_id,
                    record.auth_source,
                    record.subject,
                    record.tenant_id,
                    record.actor_id,
                    record.claims_json,
                    1 if record.mfa_satisfied else 0,
                    record.created_at,
                    record.absolute_expires_at,
                    record.idle_expires_at,
                ),
            )
        return record

    def get_session(self, session_id: str) -> Optional[MedxIdentitySession]:
        sid = (session_id or "").strip()
        if not sid:
            return None
        with self._conn() as conn:
            row = conn.execute(
                "SELECT * FROM identity_sessions WHERE session_id = ?", (sid,)
            ).fetchone()
        if row is None:
            return None
        return MedxIdentitySession(
            session_id=row["session_id"],
            auth_source=row["auth_source"],
            subject=row["subject"],
            tenant_id=row["tenant_id"],
            actor_id=row["actor_id"],
            claims_json=row["claims_json"],
            mfa_satisfied=bool(row["mfa_satisfied"]),
            created_at=row["created_at"],
            absolute_expires_at=row["absolute_expires_at"],
            idle_expires_at=row["idle_expires_at"],
        )

    def touch_session(self, session_id: str, *, idle_minutes: int) -> bool:
        now = _utc_now()
        new_idle = _iso(now + timedelta(minutes=idle_minutes))
        with self._conn() as conn:
            cur = conn.execute(
                "UPDATE identity_sessions SET idle_expires_at = ? WHERE session_id = ?",
                (new_idle, session_id),
            )
            return cur.rowcount > 0

    def delete_session(self, session_id: str) -> None:
        with self._conn() as conn:
            conn.execute("DELETE FROM identity_sessions WHERE session_id = ?", (session_id,))

    def save_pkce_state(self, state: str, code_verifier: str, nonce: str) -> None:
        with self._conn() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO oidc_pkce_state (state, code_verifier, nonce, created_at) VALUES (?, ?, ?, ?)",
                (state, code_verifier, nonce, _iso(_utc_now())),
            )

    def pop_pkce_state(self, state: str) -> Optional[tuple[str, str]]:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT code_verifier, nonce FROM oidc_pkce_state WHERE state = ?", (state,)
            ).fetchone()
            if row is None:
                return None
            conn.execute("DELETE FROM oidc_pkce_state WHERE state = ?", (state,))
            return str(row["code_verifier"]), str(row["nonce"])

    def create_break_glass(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        patient_id: str,
        reason: str,
        duration_minutes: int,
    ) -> BreakGlassGrant:
        now = _utc_now()
        grant = BreakGlassGrant(
            grant_id=uuid.uuid4().hex,
            tenant_id=tenant_id,
            actor_id=actor_id,
            patient_id=patient_id,
            reason=reason,
            created_at=_iso(now),
            expires_at=_iso(now + timedelta(minutes=duration_minutes)),
            review_status="pending",
        )
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO break_glass_grants
                (grant_id, tenant_id, actor_id, patient_id, reason, created_at, expires_at, review_status)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    grant.grant_id,
                    grant.tenant_id,
                    grant.actor_id,
                    grant.patient_id,
                    grant.reason,
                    grant.created_at,
                    grant.expires_at,
                    grant.review_status,
                ),
            )
            conn.execute(
                "INSERT INTO break_glass_review_queue (grant_id, queued_at) VALUES (?, ?)",
                (grant.grant_id, grant.created_at),
            )
        return grant

    def active_break_glass_for_actor(self, tenant_id: str, actor_id: str) -> List[BreakGlassGrant]:
        now = _iso(_utc_now())
        with self._conn() as conn:
            rows = conn.execute(
                """
                SELECT * FROM break_glass_grants
                WHERE tenant_id = ? AND actor_id = ? AND expires_at > ?
                """,
                (tenant_id, actor_id, now),
            ).fetchall()
        return [
            BreakGlassGrant(
                grant_id=r["grant_id"],
                tenant_id=r["tenant_id"],
                actor_id=r["actor_id"],
                patient_id=r["patient_id"],
                reason=r["reason"],
                created_at=r["created_at"],
                expires_at=r["expires_at"],
                review_status=r["review_status"],
            )
            for r in rows
        ]

    def list_break_glass_reviews(self, *, tenant_id: Optional[str] = None) -> List[BreakGlassGrant]:
        with self._conn() as conn:
            if tenant_id:
                rows = conn.execute(
                    "SELECT * FROM break_glass_grants WHERE tenant_id = ? ORDER BY created_at DESC",
                    (tenant_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM break_glass_grants ORDER BY created_at DESC"
                ).fetchall()
        return [
            BreakGlassGrant(
                grant_id=r["grant_id"],
                tenant_id=r["tenant_id"],
                actor_id=r["actor_id"],
                patient_id=r["patient_id"],
                reason=r["reason"],
                created_at=r["created_at"],
                expires_at=r["expires_at"],
                review_status=r["review_status"],
            )
            for r in rows
        ]

    def upsert_scim_user(
        self,
        *,
        external_id: str,
        user_name: str,
        active: bool,
        tenant_id: str,
        groups: List[str],
    ) -> ScimUserRecord:
        now = _iso(_utc_now())
        user_id = uuid.uuid4().hex
        with self._conn() as conn:
            existing = conn.execute(
                "SELECT user_id FROM scim_users WHERE external_id = ?", (external_id,)
            ).fetchone()
            if existing:
                user_id = str(existing["user_id"])
                conn.execute(
                    """
                    UPDATE scim_users
                    SET user_name = ?, active = ?, tenant_id = ?, last_active_at = ?, groups_json = ?
                    WHERE user_id = ?
                    """,
                    (user_name, 1 if active else 0, tenant_id, now, json.dumps(groups), user_id),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO scim_users
                    (user_id, external_id, user_name, active, tenant_id, last_active_at, groups_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        user_id,
                        external_id,
                        user_name,
                        1 if active else 0,
                        tenant_id,
                        now,
                        json.dumps(groups),
                    ),
                )
        return ScimUserRecord(
            user_id=user_id,
            external_id=external_id,
            user_name=user_name,
            active=active,
            tenant_id=tenant_id,
            last_active_at=now,
            groups_json=json.dumps(groups),
        )

    def list_scim_users(self, tenant_id: Optional[str] = None) -> List[ScimUserRecord]:
        with self._conn() as conn:
            if tenant_id:
                rows = conn.execute(
                    "SELECT * FROM scim_users WHERE tenant_id = ?", (tenant_id,)
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM scim_users").fetchall()
        return [
            ScimUserRecord(
                user_id=r["user_id"],
                external_id=r["external_id"],
                user_name=r["user_name"],
                active=bool(r["active"]),
                tenant_id=r["tenant_id"],
                last_active_at=r["last_active_at"],
                groups_json=r["groups_json"],
            )
            for r in rows
        ]

    def set_user_active(self, user_id: str, active: bool) -> bool:
        with self._conn() as conn:
            cur = conn.execute(
                "UPDATE scim_users SET active = ? WHERE user_id = ?", (1 if active else 0, user_id)
            )
            return cur.rowcount > 0

    def record_user_activity(self, external_id: str) -> None:
        with self._conn() as conn:
            conn.execute(
                "UPDATE scim_users SET last_active_at = ? WHERE external_id = ?",
                (_iso(_utc_now()), external_id),
            )


@lru_cache(maxsize=1)
def get_identity_store() -> IdentityStore:
    return IdentityStore()


def reset_identity_store_cache() -> None:
    get_identity_store.cache_clear()
