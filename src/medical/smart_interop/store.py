"""SQLite persistence for SMART PKCE sessions and server-side token vault."""

from __future__ import annotations

import json
import os
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Mapping, Optional

_DEFAULT_DB = Path("data/medical/smart_interop/store.db")


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class SmartInteropStore:
    def __init__(self, db_path: str | None = None) -> None:
        self.db_path = Path(db_path or os.environ.get("MEDX_SMART_INTEROP_DB") or _DEFAULT_DB)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def migrate(self) -> None:
        conn = self._conn()
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS medx_smart_pkce_session (
                state TEXT PRIMARY KEY,
                code_verifier TEXT NOT NULL,
                code_challenge TEXT NOT NULL,
                redirect_uri TEXT NOT NULL,
                launch_mode TEXT NOT NULL,
                iss TEXT,
                smart_launch TEXT,
                scopes TEXT NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                consumed_at TEXT
            );
            CREATE TABLE IF NOT EXISTS medx_smart_auth_code (
                code TEXT PRIMARY KEY,
                state TEXT NOT NULL,
                patient_fhir_id TEXT,
                fhir_user TEXT,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                exchanged_at TEXT
            );
            CREATE TABLE IF NOT EXISTS medx_smart_token_vault (
                token_id TEXT PRIMARY KEY,
                session_key TEXT NOT NULL,
                access_token TEXT NOT NULL,
                token_meta_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS medx_cds_feedback (
                feedback_id TEXT PRIMARY KEY,
                hook TEXT NOT NULL,
                card_id TEXT,
                outcome TEXT,
                payload_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            """
        )
        conn.commit()
        conn.close()

    def create_pkce_session(
        self,
        *,
        code_verifier: str,
        code_challenge: str,
        redirect_uri: str,
        launch_mode: str,
        scopes: str,
        iss: str | None,
        smart_launch: str | None,
        ttl_seconds: int,
    ) -> str:
        self.migrate()
        state = secrets.token_urlsafe(24)
        now = datetime.now(timezone.utc)
        expires = (now + timedelta(seconds=ttl_seconds)).replace(microsecond=0).isoformat()
        conn = self._conn()
        conn.execute(
            """
            INSERT INTO medx_smart_pkce_session
            (state, code_verifier, code_challenge, redirect_uri, launch_mode, iss, smart_launch, scopes, created_at, expires_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                state,
                code_verifier,
                code_challenge,
                redirect_uri,
                launch_mode,
                iss,
                smart_launch,
                scopes,
                _utc_now(),
                expires,
            ),
        )
        conn.commit()
        conn.close()
        return state

    def get_pkce_session(self, state: str) -> Optional[Dict[str, Any]]:
        self.migrate()
        conn = self._conn()
        row = conn.execute(
            "SELECT * FROM medx_smart_pkce_session WHERE state = ? AND consumed_at IS NULL",
            (state,),
        ).fetchone()
        conn.close()
        if row is None:
            return None
        if row["expires_at"] <= _utc_now():
            return None
        return dict(row)

    def consume_pkce_session(self, state: str) -> None:
        conn = self._conn()
        conn.execute(
            "UPDATE medx_smart_pkce_session SET consumed_at = ? WHERE state = ?",
            (_utc_now(), state),
        )
        conn.commit()
        conn.close()

    def issue_auth_code(
        self,
        *,
        state: str,
        patient_fhir_id: str | None,
        fhir_user: str | None,
        ttl_seconds: int,
    ) -> str:
        code = secrets.token_urlsafe(32)
        now = datetime.now(timezone.utc)
        expires = (now + timedelta(seconds=ttl_seconds)).replace(microsecond=0).isoformat()
        conn = self._conn()
        conn.execute(
            """
            INSERT INTO medx_smart_auth_code (code, state, patient_fhir_id, fhir_user, created_at, expires_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (code, state, patient_fhir_id, fhir_user, _utc_now(), expires),
        )
        conn.commit()
        conn.close()
        return code

    def exchange_auth_code(self, code: str, *, code_verifier: str) -> Optional[Dict[str, Any]]:
        self.migrate()
        conn = self._conn()
        row = conn.execute(
            "SELECT * FROM medx_smart_auth_code WHERE code = ? AND exchanged_at IS NULL",
            (code,),
        ).fetchone()
        if row is None:
            conn.close()
            return None
        if row["expires_at"] <= _utc_now():
            conn.close()
            return None
        pkce = conn.execute(
            "SELECT * FROM medx_smart_pkce_session WHERE state = ?",
            (row["state"],),
        ).fetchone()
        if pkce is None or pkce["code_verifier"] != code_verifier:
            conn.close()
            return None
        conn.execute(
            "UPDATE medx_smart_auth_code SET exchanged_at = ? WHERE code = ?",
            (_utc_now(), code),
        )
        conn.commit()
        conn.close()
        return {
            "state": row["state"],
            "patient_fhir_id": row["patient_fhir_id"],
            "fhir_user": row["fhir_user"],
            "scopes": pkce["scopes"],
            "redirect_uri": pkce["redirect_uri"],
            "launch_mode": pkce["launch_mode"],
            "iss": pkce["iss"],
        }

    def store_tokens(
        self,
        *,
        session_key: str,
        access_token: str,
        meta: Mapping[str, Any],
        ttl_seconds: int,
    ) -> str:
        token_id = secrets.token_urlsafe(16)
        now = datetime.now(timezone.utc)
        expires = (now + timedelta(seconds=ttl_seconds)).replace(microsecond=0).isoformat()
        conn = self._conn()
        conn.execute(
            """
            INSERT INTO medx_smart_token_vault (token_id, session_key, access_token, token_meta_json, created_at, expires_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (token_id, session_key, access_token, json.dumps(dict(meta), sort_keys=True), _utc_now(), expires),
        )
        conn.commit()
        conn.close()
        return token_id

    def get_tokens_by_session(self, session_key: str) -> Optional[Dict[str, Any]]:
        self.migrate()
        conn = self._conn()
        row = conn.execute(
            """
            SELECT token_id, token_meta_json, expires_at FROM medx_smart_token_vault
            WHERE session_key = ? ORDER BY created_at DESC LIMIT 1
            """,
            (session_key,),
        ).fetchone()
        conn.close()
        if row is None or row["expires_at"] <= _utc_now():
            return None
        meta = json.loads(row["token_meta_json"])
        return {"token_id": row["token_id"], "meta": meta}

    def record_cds_feedback(self, *, hook: str, card_id: str | None, outcome: str, payload: Dict[str, Any]) -> str:
        self.migrate()
        feedback_id = secrets.token_urlsafe(12)
        conn = self._conn()
        conn.execute(
            """
            INSERT INTO medx_cds_feedback (feedback_id, hook, card_id, outcome, payload_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (feedback_id, hook, card_id, outcome, json.dumps(payload, sort_keys=True), _utc_now()),
        )
        conn.commit()
        conn.close()
        return feedback_id
