"""SQLite store for patient companion requests, responses, and sharing grants."""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from threading import Lock
from typing import Any, Dict, Iterator, List, Optional, Tuple

from src.medical.patient_companion.follow_up_domain_models import (
    InformationRequest,
    InformationRequestStatus,
    PatientResponse,
    PatientResponseStatus,
    PermittedResponseType,
    SharingConsentGrant,
    SharingScope,
)


def _dumps(obj: Any) -> str:
    return json.dumps(obj, separators=(",", ":"), sort_keys=True)


def _loads(raw: Optional[str]) -> Any:
    if not raw:
        return None
    return json.loads(raw)


class PatientCompanionRepository:
    def __init__(self, db_path: str = ":memory:") -> None:
        self.db_path = db_path
        self._lock = Lock()
        if db_path != ":memory:":
            parent = os.path.dirname(db_path)
            if parent:
                os.makedirs(parent, exist_ok=True)
        self.conn = sqlite3.connect(db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self.conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS pc_information_requests (
                    request_id TEXT PRIMARY KEY,
                    obligation_id TEXT NOT NULL,
                    patient_id TEXT NOT NULL,
                    body TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_pc_req_ob ON pc_information_requests(obligation_id);
                CREATE INDEX IF NOT EXISTS idx_pc_req_patient ON pc_information_requests(patient_id);
                CREATE TABLE IF NOT EXISTS pc_patient_responses (
                    response_id TEXT PRIMARY KEY,
                    request_id TEXT NOT NULL,
                    body TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_pc_resp_request ON pc_patient_responses(request_id);
                CREATE TABLE IF NOT EXISTS pc_sharing_grants (
                    grant_id TEXT PRIMARY KEY,
                    patient_id TEXT NOT NULL,
                    body TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS pc_idempotency (
                    scope_key TEXT PRIMARY KEY,
                    payload_hash TEXT NOT NULL,
                    response TEXT NOT NULL
                );
                """
            )
            self.conn.commit()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            try:
                yield self.conn
                self.conn.commit()
            except Exception:
                self.conn.rollback()
                raise

    @staticmethod
    def payload_hash(payload: Dict[str, Any]) -> str:
        import hashlib

        return hashlib.sha256(_dumps(payload).encode()).hexdigest()

    def check_idempotency(self, scope: str, payload: Dict[str, Any]) -> Tuple[str, Optional[Dict[str, Any]]]:
        row = self.conn.execute(
            "SELECT payload_hash, response FROM pc_idempotency WHERE scope_key=?",
            (scope,),
        ).fetchone()
        if not row:
            return "new", None
        if row["payload_hash"] != self.payload_hash(payload):
            return "conflict", None
        return "replay", _loads(row["response"])

    def store_idempotency(self, scope: str, payload: Dict[str, Any], response: Dict[str, Any]) -> None:
        with self.transaction():
            self.conn.execute(
                "INSERT OR REPLACE INTO pc_idempotency (scope_key, payload_hash, response) VALUES (?,?,?)",
                (scope, self.payload_hash(payload), _dumps(response)),
            )

    def save_request(self, request: InformationRequest) -> None:
        with self.transaction():
            self.conn.execute(
                "INSERT OR REPLACE INTO pc_information_requests (request_id, obligation_id, patient_id, body) VALUES (?,?,?,?)",
                (request.request_id, request.obligation_id, request.patient_id, _dumps(request.to_dict())),
            )

    def get_request(self, request_id: str) -> Optional[InformationRequest]:
        row = self.conn.execute(
            "SELECT body FROM pc_information_requests WHERE request_id=?",
            (request_id,),
        ).fetchone()
        if not row:
            return None
        return _request_from_dict(_loads(row["body"]))

    def list_requests_for_patient(self, patient_id: str) -> List[InformationRequest]:
        rows = self.conn.execute(
            "SELECT body FROM pc_information_requests WHERE patient_id=? ORDER BY request_id",
            (patient_id,),
        ).fetchall()
        return [_request_from_dict(_loads(r["body"])) for r in rows]

    def list_requests_for_obligation(self, obligation_id: str) -> List[InformationRequest]:
        rows = self.conn.execute(
            "SELECT body FROM pc_information_requests WHERE obligation_id=? ORDER BY request_id",
            (obligation_id,),
        ).fetchall()
        return [_request_from_dict(_loads(r["body"])) for r in rows]

    def save_response(self, response: PatientResponse) -> None:
        with self.transaction():
            self.conn.execute(
                "INSERT OR REPLACE INTO pc_patient_responses (response_id, request_id, body) VALUES (?,?,?)",
                (response.response_id, response.request_id, _dumps(response.to_dict())),
            )

    def get_response(self, response_id: str) -> Optional[PatientResponse]:
        row = self.conn.execute(
            "SELECT body FROM pc_patient_responses WHERE response_id=?",
            (response_id,),
        ).fetchone()
        if not row:
            return None
        return _response_from_dict(_loads(row["body"]))

    def list_responses_for_request(self, request_id: str) -> List[PatientResponse]:
        rows = self.conn.execute(
            "SELECT body FROM pc_patient_responses WHERE request_id=? ORDER BY response_id",
            (request_id,),
        ).fetchall()
        return [_response_from_dict(_loads(r["body"])) for r in rows]

    def save_grant(self, grant: SharingConsentGrant) -> None:
        with self.transaction():
            self.conn.execute(
                "INSERT OR REPLACE INTO pc_sharing_grants (grant_id, patient_id, body) VALUES (?,?,?)",
                (grant.grant_id, grant.patient_id, _dumps(grant.to_dict())),
            )

    def list_grants(self, patient_id: str) -> List[SharingConsentGrant]:
        rows = self.conn.execute(
            "SELECT body FROM pc_sharing_grants WHERE patient_id=?",
            (patient_id,),
        ).fetchall()
        return [_grant_from_dict(_loads(r["body"])) for r in rows]


def _request_from_dict(data: Dict[str, Any]) -> InformationRequest:
    return InformationRequest(
        request_id=str(data["request_id"]),
        obligation_id=str(data["obligation_id"]),
        patient_id=str(data["patient_id"]),
        purpose=str(data["purpose"]),
        permitted_response_type=PermittedResponseType(str(data["permitted_response_type"])),
        issuing_actor_id=str(data["issuing_actor_id"]),
        due_at=str(data["due_at"]),
        version=int(data["version"]),
        patient_visible_wording=str(data["patient_visible_wording"]),
        status=InformationRequestStatus(str(data["status"])),
        created_at=str(data["created_at"]),
        updated_at=str(data["updated_at"]),
        clinician_notes=str(data.get("clinician_notes") or ""),
        preferred_locale=str(data.get("preferred_locale") or "en"),
        locale_wordings=dict(data.get("locale_wordings") or {}),
        clinical_source_id=data.get("clinical_source_id"),
        clinical_source_revision=(
            int(data["clinical_source_revision"]) if data.get("clinical_source_revision") is not None else None
        ),
        template_version_id=data.get("template_version_id"),
    )


def _response_from_dict(data: Dict[str, Any]) -> PatientResponse:
    return PatientResponse(
        response_id=str(data["response_id"]),
        request_id=str(data["request_id"]),
        obligation_id=str(data["obligation_id"]),
        patient_id=str(data["patient_id"]),
        request_version=int(data["request_version"]),
        response_revision=int(data["response_revision"]),
        body=str(data["body"]),
        patient_actor_id=str(data["patient_actor_id"]),
        status=PatientResponseStatus(str(data["status"])),
        submitted_at=str(data["submitted_at"]),
        language=str(data.get("language") or "en"),
        result_id=data.get("result_id"),
        result_version=data.get("result_version"),
        review_id=data.get("review_id"),
        prior_review_snapshots=list(data.get("prior_review_snapshots") or []),
        supersedes_response_id=data.get("supersedes_response_id"),
    )


def _grant_from_dict(data: Dict[str, Any]) -> SharingConsentGrant:
    return SharingConsentGrant(
        grant_id=str(data["grant_id"]),
        patient_id=str(data["patient_id"]),
        scope=SharingScope(str(data["scope"])),
        purpose=str(data["purpose"]),
        grant_version=int(data["grant_version"]),
        effective_at=str(data["effective_at"]),
        revoked_at=data.get("revoked_at"),
    )