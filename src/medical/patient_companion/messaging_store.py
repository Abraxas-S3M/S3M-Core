"""SQLite persistence for bilingual patient message templates and simulated deliveries."""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from threading import Lock
from typing import Any, Dict, Iterator, List, Optional

from src.medical.patient_companion.messaging_models import (
    ClinicalSourceRevision,
    OutboundMessageStatus,
    OutboundPatientMessage,
    PatientLanguagePreference,
    PatientMessageTemplateVersion,
    SimulatedDeliveryReceipt,
    TemplateApprovalStatus,
)


def _dumps(obj: Any) -> str:
    return json.dumps(obj, separators=(",", ":"), sort_keys=True)


def _loads(raw: Optional[str]) -> Any:
    if not raw:
        return None
    return json.loads(raw)


class PatientMessagingStore:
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
                CREATE TABLE IF NOT EXISTS pc_clinical_sources (
                    source_id TEXT NOT NULL,
                    revision INTEGER NOT NULL,
                    body TEXT NOT NULL,
                    PRIMARY KEY (source_id, revision)
                );
                CREATE TABLE IF NOT EXISTS pc_message_template_versions (
                    template_version_id TEXT PRIMARY KEY,
                    template_key TEXT NOT NULL,
                    body TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_pc_tpl_key ON pc_message_template_versions(template_key);
                CREATE TABLE IF NOT EXISTS pc_outbound_messages (
                    message_id TEXT PRIMARY KEY,
                    patient_id TEXT NOT NULL,
                    body TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_pc_out_patient ON pc_outbound_messages(patient_id);
                CREATE TABLE IF NOT EXISTS pc_delivery_receipts (
                    delivery_id TEXT PRIMARY KEY,
                    message_id TEXT NOT NULL,
                    delivery_key TEXT NOT NULL UNIQUE,
                    body TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_pc_del_message ON pc_delivery_receipts(message_id);
                CREATE TABLE IF NOT EXISTS pc_language_preferences (
                    patient_id TEXT PRIMARY KEY,
                    body TEXT NOT NULL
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

    def save_clinical_source(self, source: ClinicalSourceRevision) -> None:
        with self.transaction():
            self.conn.execute(
                "INSERT OR REPLACE INTO pc_clinical_sources (source_id, revision, body) VALUES (?,?,?)",
                (source.source_id, source.revision, _dumps(source.to_dict())),
            )

    def get_clinical_source(self, source_id: str, revision: int) -> Optional[ClinicalSourceRevision]:
        row = self.conn.execute(
            "SELECT body FROM pc_clinical_sources WHERE source_id=? AND revision=?",
            (source_id, revision),
        ).fetchone()
        if not row:
            return None
        data = _loads(row["body"])
        return _clinical_from_dict(data)

    def latest_clinical_revision(self, source_id: str) -> int:
        row = self.conn.execute(
            "SELECT MAX(revision) AS rev FROM pc_clinical_sources WHERE source_id=?",
            (source_id,),
        ).fetchone()
        return int(row["rev"] or 0)

    def save_template_version(self, template: PatientMessageTemplateVersion) -> None:
        with self.transaction():
            self.conn.execute(
                """
                INSERT OR REPLACE INTO pc_message_template_versions (template_version_id, template_key, body)
                VALUES (?,?,?)
                """,
                (template.template_version_id, template.template_key, _dumps(template.to_dict())),
            )

    def get_template_version(self, template_version_id: str) -> Optional[PatientMessageTemplateVersion]:
        row = self.conn.execute(
            "SELECT body FROM pc_message_template_versions WHERE template_version_id=?",
            (template_version_id,),
        ).fetchone()
        if not row:
            return None
        return _template_from_dict(_loads(row["body"]))

    def list_template_versions_for_key(self, template_key: str) -> List[PatientMessageTemplateVersion]:
        rows = self.conn.execute(
            "SELECT body FROM pc_message_template_versions WHERE template_key=?",
            (template_key,),
        ).fetchall()
        return [_template_from_dict(_loads(r["body"])) for r in rows]

    def save_outbound_message(self, message: OutboundPatientMessage) -> None:
        with self.transaction():
            self.conn.execute(
                "INSERT OR REPLACE INTO pc_outbound_messages (message_id, patient_id, body) VALUES (?,?,?)",
                (message.message_id, message.patient_id, _dumps(message.to_dict())),
            )

    def get_outbound_message(self, message_id: str) -> Optional[OutboundPatientMessage]:
        row = self.conn.execute(
            "SELECT body FROM pc_outbound_messages WHERE message_id=?",
            (message_id,),
        ).fetchone()
        if not row:
            return None
        return _outbound_from_dict(_loads(row["body"]))

    def list_outbound_for_patient(self, patient_id: str) -> List[OutboundPatientMessage]:
        rows = self.conn.execute(
            "SELECT body FROM pc_outbound_messages WHERE patient_id=? ORDER BY message_id",
            (patient_id,),
        ).fetchall()
        return [_outbound_from_dict(_loads(r["body"])) for r in rows]

    def mark_pending_stale_for_source(self, source_id: str, revision: int) -> List[str]:
        """Return message_ids marked stale when clinical source advances past pinned revision."""
        stale_ids: List[str] = []
        rows = self.conn.execute("SELECT message_id, body FROM pc_outbound_messages").fetchall()
        with self.transaction():
            for row in rows:
                msg = _outbound_from_dict(_loads(row["body"]))
                if msg.clinical_source_id != source_id:
                    continue
                if msg.clinical_source_revision >= revision:
                    continue
                if msg.status != OutboundMessageStatus.PENDING_DELIVERY:
                    continue
                msg.status = OutboundMessageStatus.STALE_NEEDS_REVIEW
                stale_ids.append(msg.message_id)
                self.conn.execute(
                    "UPDATE pc_outbound_messages SET body=? WHERE message_id=?",
                    (_dumps(msg.to_dict()), msg.message_id),
                )
        return stale_ids

    def save_delivery_receipt(self, receipt: SimulatedDeliveryReceipt) -> None:
        with self.transaction():
            self.conn.execute(
                """
                INSERT OR REPLACE INTO pc_delivery_receipts (delivery_id, message_id, delivery_key, body)
                VALUES (?,?,?,?)
                """,
                (receipt.delivery_id, receipt.message_id, receipt.delivery_key, _dumps(receipt.to_dict())),
            )

    def get_delivery_by_key(self, delivery_key: str) -> Optional[SimulatedDeliveryReceipt]:
        row = self.conn.execute(
            "SELECT body FROM pc_delivery_receipts WHERE delivery_key=?",
            (delivery_key,),
        ).fetchone()
        if not row:
            return None
        return _receipt_from_dict(_loads(row["body"]))

    def list_deliveries_for_message(self, message_id: str) -> List[SimulatedDeliveryReceipt]:
        rows = self.conn.execute(
            "SELECT body FROM pc_delivery_receipts WHERE message_id=? ORDER BY delivery_id",
            (message_id,),
        ).fetchall()
        return [_receipt_from_dict(_loads(r["body"])) for r in rows]

    def save_language_preference(self, pref: PatientLanguagePreference) -> None:
        with self.transaction():
            self.conn.execute(
                "INSERT OR REPLACE INTO pc_language_preferences (patient_id, body) VALUES (?,?)",
                (pref.patient_id, _dumps(pref.to_dict())),
            )

    def get_language_preference(self, patient_id: str) -> Optional[PatientLanguagePreference]:
        row = self.conn.execute(
            "SELECT body FROM pc_language_preferences WHERE patient_id=?",
            (patient_id,),
        ).fetchone()
        if not row:
            return None
        data = _loads(row["body"])
        return PatientLanguagePreference(
            patient_id=str(data["patient_id"]),
            language=str(data["language"]),
            updated_at=str(data["updated_at"]),
        )


def _clinical_from_dict(data: Dict[str, Any]) -> ClinicalSourceRevision:
    return ClinicalSourceRevision(
        source_id=str(data["source_id"]),
        revision=int(data["revision"]),
        language=str(data["language"]),
        linked_record_id=str(data["linked_record_id"]),
        wording=str(data["wording"]),
        created_at=str(data["created_at"]),
    )


def _template_from_dict(data: Dict[str, Any]) -> PatientMessageTemplateVersion:
    return PatientMessageTemplateVersion(
        template_version_id=str(data["template_version_id"]),
        template_key=str(data["template_key"]),
        version=int(data["version"]),
        language=str(data["language"]),
        intended_use=str(data["intended_use"]),
        approving_role=str(data["approving_role"]),
        effective_at=str(data["effective_at"]),
        status=TemplateApprovalStatus(str(data["status"])),
        clinical_source_id=str(data["clinical_source_id"]),
        clinical_source_revision=int(data["clinical_source_revision"]),
        body=str(data["body"]),
        translation_of_language=data.get("translation_of_language"),
        approved_at=data.get("approved_at"),
    )


def _outbound_from_dict(data: Dict[str, Any]) -> OutboundPatientMessage:
    return OutboundPatientMessage(
        message_id=str(data["message_id"]),
        patient_id=str(data["patient_id"]),
        episode_id=str(data["episode_id"]),
        template_version_id=str(data["template_version_id"]),
        clinical_source_id=str(data["clinical_source_id"]),
        clinical_source_revision=int(data["clinical_source_revision"]),
        status=OutboundMessageStatus(str(data["status"])),
        created_at=str(data["created_at"]),
        information_request_id=data.get("information_request_id"),
    )


def _receipt_from_dict(data: Dict[str, Any]) -> SimulatedDeliveryReceipt:
    return SimulatedDeliveryReceipt(
        delivery_id=str(data["delivery_id"]),
        message_id=str(data["message_id"]),
        delivery_key=str(data["delivery_key"]),
        delivered_at=str(data["delivered_at"]),
        language_shown=str(data["language_shown"]),
        text_shown=str(data["text_shown"]),
        used_fallback=bool(data.get("used_fallback")),
        language_preference_at_delivery=str(data["language_preference_at_delivery"]),
        sharing_scopes_active=list(data.get("sharing_scopes_active") or []),
        template_version_id=str(data.get("template_version_id") or ""),
    )