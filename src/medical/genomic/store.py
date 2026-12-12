"""SQLite persistence for immutable germline laboratory report revisions."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence

from src.medical.genomic.matching import VariantMatchKey, build_match_key
from src.medical.genomic.models import (
    AssertionLayer,
    ClinicianReviewRecord,
    GermlineReportPayload,
    LabInterpretationFields,
    ReportedVariantIdentity,
    StatementCitation,
    UnresolvedVariantEntry,
    VariantReferenceContext,
)
from src.medical.workflow.db import get_medx_workflow_connection, migrate_schema


def _utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def migrate_genomic_schema(conn: sqlite3.Connection | None = None) -> None:
    migrate_schema(conn)
    db = conn or get_medx_workflow_connection()
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS genomic_lab_report_revision (
            revision_id TEXT PRIMARY KEY,
            patient_id TEXT NOT NULL,
            source_id TEXT NOT NULL,
            source_namespace TEXT NOT NULL,
            report_id TEXT NOT NULL,
            upstream_version TEXT NOT NULL,
            predecessor_revision_id TEXT,
            learned_at TEXT NOT NULL,
            medx_recorded_at TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            match_key_digest TEXT,
            intake_outcome TEXT NOT NULL,
            semantic_digest TEXT NOT NULL,
            amended INTEGER NOT NULL DEFAULT 0,
            superseded_by_revision_id TEXT
        );

        CREATE UNIQUE INDEX IF NOT EXISTS idx_genomic_report_version
            ON genomic_lab_report_revision(patient_id, source_namespace, report_id, upstream_version);

        CREATE INDEX IF NOT EXISTS idx_genomic_report_patient
            ON genomic_lab_report_revision(patient_id, learned_at);

        CREATE TABLE IF NOT EXISTS genomic_source_classification (
            assertion_id TEXT PRIMARY KEY,
            report_revision_id TEXT NOT NULL REFERENCES genomic_lab_report_revision(revision_id),
            patient_id TEXT NOT NULL,
            source_id TEXT NOT NULL,
            match_key_digest TEXT,
            layer TEXT NOT NULL,
            classification TEXT NOT NULL,
            summary TEXT NOT NULL,
            citations_json TEXT NOT NULL,
            learned_at TEXT NOT NULL,
            medx_recorded_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_genomic_class_patient
            ON genomic_source_classification(patient_id, match_key_digest, learned_at);

        CREATE TABLE IF NOT EXISTS genomic_unresolved_variant (
            entry_id TEXT PRIMARY KEY,
            report_revision_id TEXT NOT NULL,
            patient_id TEXT NOT NULL,
            source_id TEXT NOT NULL,
            reported_variant_id TEXT NOT NULL,
            missing_fields_json TEXT NOT NULL,
            recorded_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS genomic_clinician_review (
            review_id TEXT PRIMARY KEY,
            report_revision_id TEXT NOT NULL,
            patient_id TEXT NOT NULL,
            reviewer_id TEXT NOT NULL,
            recorded_at TEXT NOT NULL,
            summary TEXT NOT NULL,
            citations_json TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS genomic_intake_conflict (
            conflict_id TEXT PRIMARY KEY,
            patient_id TEXT NOT NULL,
            source_namespace TEXT NOT NULL,
            report_id TEXT NOT NULL,
            upstream_version TEXT NOT NULL,
            existing_revision_id TEXT NOT NULL,
            attempted_payload_json TEXT NOT NULL,
            recorded_at TEXT NOT NULL
        );
        """
    )
    db.commit()


def _semantic_digest(payload: Dict[str, Any]) -> str:
    import hashlib

    material = json.dumps(payload, sort_keys=True, ensure_ascii=True).encode("utf-8")
    return hashlib.sha256(material).hexdigest()


def _payload_from_row(row: sqlite3.Row) -> Dict[str, Any]:
    from src.medical.genomic.payload_encryption import maybe_decrypt_payload

    raw = maybe_decrypt_payload(str(row["payload_json"] or "{}"))
    return json.loads(raw or "{}")


def _variant_from_storage(storage: Dict[str, Any]) -> ReportedVariantIdentity:
    var = storage.get("variant") or {}
    ref = var.get("reference_assembly")
    tr = var.get("transcript_id")
    return ReportedVariantIdentity(
        namespace=str(var.get("namespace") or ""),
        reported_variant_id=str(var.get("reported_variant_id") or ""),
        reference=VariantReferenceContext(
            reference_assembly=None if ref in (None, "unreported", "unknown") else str(ref),
            transcript_id=None if tr in (None, "unreported", "unknown") else str(tr),
        ),
    )


class GenomicEvidenceStore:
    def __init__(self, conn: Optional[sqlite3.Connection] = None) -> None:
        self._conn = conn

    @property
    def conn(self) -> sqlite3.Connection:
        if self._conn is None:
            migrate_genomic_schema()
            return get_medx_workflow_connection()
        migrate_genomic_schema(self._conn)
        return self._conn

    def intake_report(self, payload: GermlineReportPayload) -> Dict[str, Any]:
        migrate_genomic_schema(self.conn)
        storage = payload.to_storage_dict()
        digest = _semantic_digest(storage)
        match_diag = build_match_key(payload.variant)
        match_digest = match_diag.key.digest() if match_diag.key else None

        existing = self.conn.execute(
            """
            SELECT revision_id, semantic_digest, payload_json FROM genomic_lab_report_revision
            WHERE patient_id=? AND source_namespace=? AND report_id=? AND upstream_version=?;
            """,
            (payload.patient_id, payload.source_namespace, payload.report_id, payload.upstream_version),
        ).fetchone()

        if existing:
            if str(existing["semantic_digest"]) == digest:
                return {
                    "outcome": "duplicate",
                    "revision_id": str(existing["revision_id"]),
                }
            conflict_id = str(uuid.uuid4())
            self.conn.execute(
                """
                INSERT INTO genomic_intake_conflict
                (conflict_id, patient_id, source_namespace, report_id, upstream_version,
                 existing_revision_id, attempted_payload_json, recorded_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    conflict_id,
                    payload.patient_id,
                    payload.source_namespace,
                    payload.report_id,
                    payload.upstream_version,
                    existing["revision_id"],
                    json.dumps(storage, ensure_ascii=True),
                    _utc_iso(),
                ),
            )
            self.conn.commit()
            return {
                "outcome": "conflicting",
                "revision_id": str(existing["revision_id"]),
                "conflict_id": conflict_id,
            }

        predecessor_revision_id: Optional[str] = None
        if payload.predecessor_upstream_version:
            pred = self.conn.execute(
                """
                SELECT revision_id FROM genomic_lab_report_revision
                WHERE patient_id=? AND source_namespace=? AND report_id=? AND upstream_version=?;
                """,
                (
                    payload.patient_id,
                    payload.source_namespace,
                    payload.report_id,
                    payload.predecessor_upstream_version,
                ),
            ).fetchone()
            if pred:
                predecessor_revision_id = str(pred["revision_id"])
                if payload.amended:
                    self.conn.execute(
                        """
                        UPDATE genomic_lab_report_revision
                        SET superseded_by_revision_id = NULL
                        WHERE revision_id=?;
                        """,
                        (predecessor_revision_id,),
                    )

        revision_id = str(uuid.uuid4())
        recorded = _utc_iso()
        from src.medical.genomic.payload_encryption import maybe_encrypt_payload, tenant_id_for_patient

        tenant_id = tenant_id_for_patient(payload.patient_id)
        payload_blob = maybe_encrypt_payload(
            json.dumps(storage, ensure_ascii=True),
            revision_id=revision_id,
            tenant_id=tenant_id,
        )
        self.conn.execute(
            """
            INSERT INTO genomic_lab_report_revision
            (revision_id, patient_id, source_id, source_namespace, report_id, upstream_version,
             predecessor_revision_id, learned_at, medx_recorded_at, payload_json, match_key_digest,
             intake_outcome, semantic_digest, amended, superseded_by_revision_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL);
            """,
            (
                revision_id,
                payload.patient_id,
                payload.source_id,
                payload.source_namespace,
                payload.report_id,
                payload.upstream_version,
                predecessor_revision_id,
                payload.learned_at,
                recorded,
                payload_blob,
                match_digest,
                "accepted",
                digest,
                1 if payload.amended else 0,
            ),
        )

        if predecessor_revision_id and payload.amended:
            self.conn.execute(
                """
                UPDATE genomic_lab_report_revision
                SET superseded_by_revision_id=?
                WHERE revision_id=?;
                """,
                (revision_id, predecessor_revision_id),
            )

        citations = payload.lab_interpretation.citations

        self._insert_lab_assertion(
            report_revision_id=revision_id,
            patient_id=payload.patient_id,
            source_id=payload.source_id,
            match_key_digest=match_digest,
            interpretation=payload.lab_interpretation,
            citations=citations,
            learned_at=payload.learned_at,
        )

        unresolved_id: Optional[str] = None
        if not match_diag.confident:
            unresolved_id = str(uuid.uuid4())
            self.conn.execute(
                """
                INSERT INTO genomic_unresolved_variant
                (entry_id, report_revision_id, patient_id, source_id, reported_variant_id,
                 missing_fields_json, recorded_at)
                VALUES (?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    unresolved_id,
                    revision_id,
                    payload.patient_id,
                    payload.source_id,
                    payload.variant.reported_variant_id,
                    json.dumps(list(match_diag.missing_fields)),
                    recorded,
                ),
            )

        self.conn.commit()
        return {
            "outcome": "accepted",
            "revision_id": revision_id,
            "predecessor_revision_id": predecessor_revision_id,
            "unresolved_entry_id": unresolved_id,
            "match_key_digest": match_digest,
        }

    def _insert_lab_assertion(
        self,
        *,
        report_revision_id: str,
        patient_id: str,
        source_id: str,
        match_key_digest: Optional[str],
        interpretation: LabInterpretationFields,
        citations: Sequence[StatementCitation],
        learned_at: str,
        classification_override: Optional[str] = None,
    ) -> str:
        assertion_id = str(uuid.uuid4())
        self.conn.execute(
            """
            INSERT INTO genomic_source_classification
            (assertion_id, report_revision_id, patient_id, source_id, match_key_digest, layer,
             classification, summary, citations_json, learned_at, medx_recorded_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                assertion_id,
                report_revision_id,
                patient_id,
                source_id,
                match_key_digest,
                AssertionLayer.LAB_INTERPRETATION.value,
                classification_override or interpretation.classification,
                interpretation.summary,
                json.dumps([c.to_dict() for c in citations], ensure_ascii=True),
                learned_at,
                _utc_iso(),
            ),
        )
        return assertion_id

    def record_conflicting_classification_delivery(
        self,
        *,
        base_revision_id: str,
        classification: str,
        summary: str,
        learned_at: str,
    ) -> str:
        """Second lab assertion on same revision version — kept as separate source row."""
        row = self.get_revision(base_revision_id)
        storage = _payload_from_row(row)
        interp = storage.get("lab_interpretation") or {}
        cites_raw = interp.get("citations") or []
        citations = tuple(StatementCitation.from_dict(c) for c in cites_raw)
        fields = LabInterpretationFields(
            classification=classification,
            summary=summary,
            citations=citations,
        )
        aid = self._insert_lab_assertion(
            report_revision_id=base_revision_id,
            patient_id=str(row["patient_id"]),
            source_id=str(row["source_id"]),
            match_key_digest=row["match_key_digest"],
            interpretation=fields,
            citations=citations,
            learned_at=learned_at,
            classification_override=classification,
        )
        self.conn.commit()
        return aid

    def bind_report_to_patient(self, revision_id: str, patient_id: str) -> None:
        """Wrong-patient binding is rejected at intake; this updates only test hooks."""
        row = self.get_revision(revision_id)
        if str(row["patient_id"]) != patient_id:
            raise ValueError("patient_binding_mismatch")

    def get_revision(self, revision_id: str) -> sqlite3.Row:
        row = self.conn.execute(
            "SELECT * FROM genomic_lab_report_revision WHERE revision_id=?;",
            (revision_id,),
        ).fetchone()
        if not row:
            raise KeyError(revision_id)
        return row

    def list_patient_revisions(
        self, patient_id: str, *, learned_before: Optional[str] = None
    ) -> List[sqlite3.Row]:
        if learned_before:
            return list(
                self.conn.execute(
                    """
                    SELECT * FROM genomic_lab_report_revision
                    WHERE patient_id=? AND learned_at <= ?
                    ORDER BY learned_at, medx_recorded_at;
                    """,
                    (patient_id, learned_before),
                ).fetchall()
            )
        return list(
            self.conn.execute(
                """
                SELECT * FROM genomic_lab_report_revision
                WHERE patient_id=?
                ORDER BY learned_at, medx_recorded_at;
                """,
                (patient_id,),
            ).fetchall()
        )

    def list_classifications_for_revision(self, revision_id: str) -> List[sqlite3.Row]:
        return list(
            self.conn.execute(
                """
                SELECT * FROM genomic_source_classification
                WHERE report_revision_id=?
                ORDER BY medx_recorded_at;
                """,
                (revision_id,),
            ).fetchall()
        )

    def list_unresolved(self, patient_id: str) -> List[UnresolvedVariantEntry]:
        rows = self.conn.execute(
            "SELECT * FROM genomic_unresolved_variant WHERE patient_id=?;",
            (patient_id,),
        ).fetchall()
        out: List[UnresolvedVariantEntry] = []
        for row in rows:
            out.append(
                UnresolvedVariantEntry(
                    entry_id=row["entry_id"],
                    patient_id=row["patient_id"],
                    source_id=row["source_id"],
                    reported_variant_id=row["reported_variant_id"],
                    missing_fields=tuple(json.loads(row["missing_fields_json"] or "[]")),
                    report_revision_id=row["report_revision_id"],
                    recorded_at=row["recorded_at"],
                )
            )
        return out

    def record_clinician_review(self, record: ClinicianReviewRecord) -> None:
        self.conn.execute(
            """
            INSERT INTO genomic_clinician_review
            (review_id, report_revision_id, patient_id, reviewer_id, recorded_at, summary, citations_json)
            VALUES (?, ?, ?, ?, ?, ?, ?);
            """,
            (
                record.review_id,
                record.report_revision_id,
                record.patient_id,
                record.reviewer_id,
                record.recorded_at,
                record.summary,
                json.dumps([c.to_dict() for c in record.citations], ensure_ascii=True),
            ),
        )
        self.conn.commit()

    def list_clinician_reviews(self, report_revision_id: str) -> List[Dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM genomic_clinician_review WHERE report_revision_id=? ORDER BY recorded_at;",
            (report_revision_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def match_key_for_revision(self, revision_id: str) -> Optional[VariantMatchKey]:
        row = self.get_revision(revision_id)
        digest = row["match_key_digest"]
        if not digest:
            return None
        storage = _payload_from_row(row)
        variant = _variant_from_storage(storage)
        diag = build_match_key(variant)
        return diag.key