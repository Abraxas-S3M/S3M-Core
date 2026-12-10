"""SQLite persistence for launch tickets, authorization codes, and MEDX hospital sessions."""

from __future__ import annotations

import json
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from src.medical.workflow.db import get_medx_workflow_connection, migrate_schema
from src.medical.workflow.hospital_launch.models import VerifiedLaunchContext


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _parse_ctx(raw: str) -> VerifiedLaunchContext:
    data = json.loads(raw)
    return VerifiedLaunchContext(**data)


class HospitalLaunchStore:
    def migrate(self) -> None:
        migrate_schema()
        conn = get_medx_workflow_connection()
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS medx_hospital_launch_pending (
                launch_id TEXT PRIMARY KEY,
                context_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                consumed_at TEXT
            );
            CREATE TABLE IF NOT EXISTS medx_hospital_launch_code (
                code TEXT PRIMARY KEY,
                launch_id TEXT NOT NULL,
                clinician_id TEXT NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                exchanged_at TEXT
            );
            CREATE TABLE IF NOT EXISTS medx_hospital_launch_session (
                session_id TEXT PRIMARY KEY,
                context_json TEXT NOT NULL,
                clinician_id TEXT NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                revoked_at TEXT
            );
            CREATE TABLE IF NOT EXISTS medx_hospital_idp_session (
                idp_session_id TEXT PRIMARY KEY,
                clinician_id TEXT NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_hospital_launch_code_launch
                ON medx_hospital_launch_code(launch_id);
            """
        )
        conn.commit()

    def create_pending_launch(self, ctx: VerifiedLaunchContext, *, ttl_seconds: int) -> str:
        self.migrate()
        launch_id = secrets.token_urlsafe(16)
        now = datetime.now(timezone.utc)
        expires = (now + timedelta(seconds=ttl_seconds)).replace(microsecond=0).isoformat()
        conn = get_medx_workflow_connection()
        conn.execute(
            """
            INSERT INTO medx_hospital_launch_pending (launch_id, context_json, created_at, expires_at)
            VALUES (?, ?, ?, ?)
            """,
            (launch_id, json.dumps(ctx.__dict__, sort_keys=True), _utc_now(), expires),
        )
        conn.commit()
        return launch_id

    def get_pending_launch(self, launch_id: str) -> Optional[VerifiedLaunchContext]:
        self.migrate()
        row = get_medx_workflow_connection().execute(
            """
            SELECT context_json, expires_at, consumed_at
            FROM medx_hospital_launch_pending WHERE launch_id = ?
            """,
            (launch_id,),
        ).fetchone()
        if row is None:
            return None
        if row["consumed_at"]:
            return None
        if str(row["expires_at"]) < _utc_now():
            return None
        return _parse_ctx(str(row["context_json"]))

    def consume_pending_launch(self, launch_id: str) -> bool:
        self.migrate()
        conn = get_medx_workflow_connection()
        cur = conn.execute(
            """
            UPDATE medx_hospital_launch_pending
            SET consumed_at = ?
            WHERE launch_id = ? AND consumed_at IS NULL AND expires_at >= ?
            """,
            (_utc_now(), launch_id, _utc_now()),
        )
        conn.commit()
        return cur.rowcount == 1

    def issue_authorization_code(self, *, launch_id: str, clinician_id: str, ttl_seconds: int) -> str:
        self.migrate()
        code = secrets.token_urlsafe(24)
        now = datetime.now(timezone.utc)
        expires = (now + timedelta(seconds=ttl_seconds)).replace(microsecond=0).isoformat()
        conn = get_medx_workflow_connection()
        conn.execute(
            """
            INSERT INTO medx_hospital_launch_code (code, launch_id, clinician_id, created_at, expires_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (code, launch_id, clinician_id, _utc_now(), expires),
        )
        conn.commit()
        return code

    def exchange_code(self, code: str) -> Optional[Dict[str, str]]:
        self.migrate()
        conn = get_medx_workflow_connection()
        row = conn.execute(
            """
            SELECT code, launch_id, clinician_id, expires_at, exchanged_at
            FROM medx_hospital_launch_code WHERE code = ?
            """,
            (code,),
        ).fetchone()
        if row is None:
            return None
        if row["exchanged_at"]:
            return None
        if str(row["expires_at"]) < _utc_now():
            return None
        cur = conn.execute(
            """
            UPDATE medx_hospital_launch_code SET exchanged_at = ?
            WHERE code = ? AND exchanged_at IS NULL
            """,
            (_utc_now(), code),
        )
        conn.commit()
        if cur.rowcount != 1:
            return None
        return {
            "launch_id": str(row["launch_id"]),
            "clinician_id": str(row["clinician_id"]),
        }

    def create_session(
        self, *, ctx: VerifiedLaunchContext, session_ttl_seconds: int
    ) -> tuple[str, str]:
        self.migrate()
        session_id = secrets.token_urlsafe(32)
        now = datetime.now(timezone.utc)
        expires = (now + timedelta(seconds=session_ttl_seconds)).replace(microsecond=0).isoformat()
        conn = get_medx_workflow_connection()
        conn.execute(
            """
            INSERT INTO medx_hospital_launch_session
                (session_id, context_json, clinician_id, created_at, expires_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (session_id, json.dumps(ctx.__dict__, sort_keys=True), ctx.clinician_id, _utc_now(), expires),
        )
        conn.commit()
        return session_id, expires

    def get_session(self, session_id: str) -> Optional[tuple[VerifiedLaunchContext, str]]:
        self.migrate()
        row = get_medx_workflow_connection().execute(
            """
            SELECT context_json, expires_at, revoked_at
            FROM medx_hospital_launch_session WHERE session_id = ?
            """,
            (session_id,),
        ).fetchone()
        if row is None or row["revoked_at"]:
            return None
        expires_at = str(row["expires_at"])
        if expires_at < _utc_now():
            return None
        return _parse_ctx(str(row["context_json"])), expires_at

    def update_session_context(self, session_id: str, ctx: VerifiedLaunchContext) -> bool:
        self.migrate()
        conn = get_medx_workflow_connection()
        cur = conn.execute(
            """
            UPDATE medx_hospital_launch_session
            SET context_json = ?
            WHERE session_id = ? AND revoked_at IS NULL AND expires_at >= ?
            """,
            (json.dumps(ctx.__dict__, sort_keys=True), session_id, _utc_now()),
        )
        conn.commit()
        return cur.rowcount == 1

    def revoke_session(self, session_id: str) -> None:
        self.migrate()
        conn = get_medx_workflow_connection()
        conn.execute(
            "UPDATE medx_hospital_launch_session SET revoked_at = ? WHERE session_id = ?",
            (_utc_now(), session_id),
        )
        conn.commit()

    def create_idp_session(self, clinician_id: str, *, ttl_seconds: int = 28800) -> str:
        self.migrate()
        sid = secrets.token_urlsafe(24)
        expires = (
            datetime.now(timezone.utc) + timedelta(seconds=ttl_seconds)
        ).replace(microsecond=0).isoformat()
        conn = get_medx_workflow_connection()
        conn.execute(
            """
            INSERT INTO medx_hospital_idp_session (idp_session_id, clinician_id, created_at, expires_at)
            VALUES (?, ?, ?, ?)
            """,
            (sid, clinician_id, _utc_now(), expires),
        )
        conn.commit()
        return sid

    def resolve_idp_session(self, idp_session_id: str) -> Optional[str]:
        self.migrate()
        row = get_medx_workflow_connection().execute(
            """
            SELECT clinician_id, expires_at FROM medx_hospital_idp_session WHERE idp_session_id = ?
            """,
            (idp_session_id,),
        ).fetchone()
        if row is None or str(row["expires_at"]) < _utc_now():
            return None
        return str(row["clinician_id"])