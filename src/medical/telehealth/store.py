"""SQLite store for telehealth visits — isolated per-tenant synthetic operations."""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from typing import Any, Optional

from src.medical.telehealth.models import (
    AfterVisitSummaryDraft,
    Participant,
    PrevisitQuestionnaire,
    VisitBriefDraft,
    VisitNoteDraft,
    VisitRecord,
    VisitStatus,
    VisitTranscript,
    VisitType,
)


def _json_dumps(obj: Any) -> str:
    return json.dumps(obj, separators=(",", ":"), sort_keys=True, default=str)


def resolve_telehealth_db_path() -> str:
    override = (os.environ.get("S3M_MEDX_TELEHEALTH_DB") or "").strip()
    if override:
        return override
    return "data/medical/telehealth/medx_telehealth.db"


class TelehealthStore:
    def __init__(self, db_path: Optional[str] = None) -> None:
        self.db_path = db_path or ":memory:"
        self._lock = threading.RLock()
        if self.db_path != ":memory:":
            parent = os.path.dirname(self.db_path)
            if parent:
                os.makedirs(parent, exist_ok=True)
        self.conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self.conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS telehealth_visit (
                    visit_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    patient_id TEXT NOT NULL,
                    clinician_id TEXT NOT NULL,
                    visit_type TEXT NOT NULL,
                    status TEXT NOT NULL,
                    scheduled_at TEXT,
                    evidence_twin_patient_id TEXT,
                    pet_fact_refs_json TEXT NOT NULL DEFAULT '[]',
                    participants_json TEXT NOT NULL DEFAULT '[]',
                    fhir_encounter_json TEXT,
                    room_name TEXT,
                    recording_enabled INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS telehealth_previsit (
                    visit_id TEXT PRIMARY KEY,
                    responses_json TEXT NOT NULL DEFAULT '{}',
                    completed_at TEXT
                );
                CREATE TABLE IF NOT EXISTS telehealth_brief (
                    visit_id TEXT PRIMARY KEY,
                    brief_json TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS telehealth_avs (
                    visit_id TEXT NOT NULL,
                    locale TEXT NOT NULL,
                    avs_json TEXT NOT NULL,
                    PRIMARY KEY (visit_id, locale)
                );
                CREATE TABLE IF NOT EXISTS telehealth_transcript (
                    visit_id TEXT PRIMARY KEY,
                    transcript_json TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS telehealth_visit_note (
                    visit_id TEXT PRIMARY KEY,
                    note_json TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS telehealth_audio_asset (
                    visit_id TEXT PRIMARY KEY,
                    audio_path TEXT NOT NULL,
                    retention_seconds INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );
                """
            )

    def insert_visit(self, record: VisitRecord) -> None:
        with self._lock:
            self.conn.execute(
                """
                INSERT INTO telehealth_visit (
                    visit_id, tenant_id, patient_id, clinician_id, visit_type, status,
                    scheduled_at, evidence_twin_patient_id, pet_fact_refs_json,
                    participants_json, fhir_encounter_json, room_name, recording_enabled,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.visit_id,
                    record.tenant_id,
                    record.patient_id,
                    record.clinician_id,
                    record.visit_type.value,
                    record.status.value,
                    record.scheduled_at,
                    record.evidence_twin_patient_id,
                    _json_dumps(record.pet_fact_refs),
                    _json_dumps([p.model_dump() for p in record.participants]),
                    _json_dumps(record.fhir_encounter) if record.fhir_encounter else None,
                    record.room_name,
                    1 if record.recording_enabled else 0,
                    record.created_at,
                    record.updated_at,
                ),
            )
            self.conn.commit()

    def update_visit(self, record: VisitRecord) -> None:
        with self._lock:
            self.conn.execute(
                """
                UPDATE telehealth_visit SET
                    status = ?, scheduled_at = ?, participants_json = ?,
                    fhir_encounter_json = ?, room_name = ?, recording_enabled = ?, updated_at = ?
                WHERE visit_id = ?
                """,
                (
                    record.status.value,
                    record.scheduled_at,
                    _json_dumps([p.model_dump() for p in record.participants]),
                    _json_dumps(record.fhir_encounter) if record.fhir_encounter else None,
                    record.room_name,
                    1 if record.recording_enabled else 0,
                    record.updated_at,
                    record.visit_id,
                ),
            )
            self.conn.commit()

    def get_visit(self, visit_id: str) -> Optional[VisitRecord]:
        with self._lock:
            row = self.conn.execute(
                "SELECT * FROM telehealth_visit WHERE visit_id = ?", (visit_id,)
            ).fetchone()
        if row is None:
            return None
        return self._row_to_visit(row)

    def _row_to_visit(self, row: sqlite3.Row) -> VisitRecord:
        parts = json.loads(row["participants_json"] or "[]")
        fhir = json.loads(row["fhir_encounter_json"]) if row["fhir_encounter_json"] else None
        return VisitRecord(
            visit_id=row["visit_id"],
            tenant_id=row["tenant_id"],
            patient_id=row["patient_id"],
            clinician_id=row["clinician_id"],
            visit_type=VisitType(row["visit_type"]),
            status=VisitStatus(row["status"]),
            scheduled_at=row["scheduled_at"],
            evidence_twin_patient_id=row["evidence_twin_patient_id"],
            pet_fact_refs=json.loads(row["pet_fact_refs_json"] or "[]"),
            participants=[Participant(**p) for p in parts],
            fhir_encounter=fhir,
            room_name=row["room_name"],
            recording_enabled=bool(row["recording_enabled"]),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def save_previsit(self, questionnaire: PrevisitQuestionnaire) -> None:
        with self._lock:
            self.conn.execute(
                """
                INSERT OR REPLACE INTO telehealth_previsit (visit_id, responses_json, completed_at)
                VALUES (?, ?, ?)
                """,
                (questionnaire.visit_id, _json_dumps(questionnaire.responses), questionnaire.completed_at),
            )
            self.conn.commit()

    def get_previsit(self, visit_id: str) -> Optional[PrevisitQuestionnaire]:
        with self._lock:
            row = self.conn.execute(
                "SELECT * FROM telehealth_previsit WHERE visit_id = ?", (visit_id,)
            ).fetchone()
        if row is None:
            return None
        return PrevisitQuestionnaire(
            visit_id=row["visit_id"],
            responses=json.loads(row["responses_json"] or "{}"),
            completed_at=row["completed_at"],
        )

    def save_brief(self, brief: VisitBriefDraft) -> None:
        with self._lock:
            self.conn.execute(
                "INSERT OR REPLACE INTO telehealth_brief (visit_id, brief_json) VALUES (?, ?)",
                (brief.visit_id, brief.model_dump_json()),
            )
            self.conn.commit()

    def get_brief(self, visit_id: str) -> Optional[VisitBriefDraft]:
        with self._lock:
            row = self.conn.execute(
                "SELECT brief_json FROM telehealth_brief WHERE visit_id = ?", (visit_id,)
            ).fetchone()
        if row is None:
            return None
        return VisitBriefDraft.model_validate_json(row["brief_json"])

    def save_avs(self, avs: AfterVisitSummaryDraft) -> None:
        with self._lock:
            self.conn.execute(
                "INSERT OR REPLACE INTO telehealth_avs (visit_id, locale, avs_json) VALUES (?, ?, ?)",
                (avs.visit_id, avs.locale, avs.model_dump_json()),
            )
            self.conn.commit()

    def get_avs(self, visit_id: str, locale: str) -> Optional[AfterVisitSummaryDraft]:
        with self._lock:
            row = self.conn.execute(
                "SELECT avs_json FROM telehealth_avs WHERE visit_id = ? AND locale = ?",
                (visit_id, locale),
            ).fetchone()
        if row is None:
            return None
        return AfterVisitSummaryDraft.model_validate_json(row["avs_json"])

    def save_transcript(self, transcript: VisitTranscript) -> None:
        with self._lock:
            self.conn.execute(
                "INSERT OR REPLACE INTO telehealth_transcript (visit_id, transcript_json) VALUES (?, ?)",
                (transcript.visit_id, transcript.model_dump_json()),
            )
            self.conn.commit()

    def get_transcript(self, visit_id: str) -> Optional[VisitTranscript]:
        with self._lock:
            row = self.conn.execute(
                "SELECT transcript_json FROM telehealth_transcript WHERE visit_id = ?",
                (visit_id,),
            ).fetchone()
        if row is None:
            return None
        return VisitTranscript.model_validate_json(row["transcript_json"])

    def save_visit_note(self, note: VisitNoteDraft) -> None:
        with self._lock:
            self.conn.execute(
                "INSERT OR REPLACE INTO telehealth_visit_note (visit_id, note_json) VALUES (?, ?)",
                (note.visit_id, note.model_dump_json()),
            )
            self.conn.commit()

    def get_visit_note(self, visit_id: str) -> Optional[VisitNoteDraft]:
        with self._lock:
            row = self.conn.execute(
                "SELECT note_json FROM telehealth_visit_note WHERE visit_id = ?",
                (visit_id,),
            ).fetchone()
        if row is None:
            return None
        return VisitNoteDraft.model_validate_json(row["note_json"])

    def save_audio_path(self, visit_id: str, audio_path: str, *, retention_seconds: int) -> None:
        from src.medical.telehealth.models import utc_now_iso

        with self._lock:
            self.conn.execute(
                """
                INSERT OR REPLACE INTO telehealth_audio_asset
                (visit_id, audio_path, retention_seconds, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (visit_id, audio_path, retention_seconds, utc_now_iso()),
            )
            self.conn.commit()

    def get_audio_path(self, visit_id: str) -> Optional[str]:
        with self._lock:
            row = self.conn.execute(
                "SELECT audio_path FROM telehealth_audio_asset WHERE visit_id = ?",
                (visit_id,),
            ).fetchone()
        if row is None:
            return None
        return str(row["audio_path"])

    def clear_audio_path(self, visit_id: str) -> None:
        with self._lock:
            self.conn.execute("DELETE FROM telehealth_audio_asset WHERE visit_id = ?", (visit_id,))
            self.conn.commit()
