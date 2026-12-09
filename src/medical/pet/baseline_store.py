"""PET persistence — observations, reproducible baseline snapshots, timeline entries."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any, Dict, List, Optional, Sequence

from src.medical.pet.observation_models import ObservationLifecycle, VersionedNumericObservation
from src.medical.pet.personal_baseline import PersonalBaselineResult
from src.medical.workflow.db import get_medx_workflow_connection, migrate_schema


def _utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def migrate_pet_schema(conn: sqlite3.Connection | None = None) -> None:
    migrate_schema(conn)
    db = conn or get_medx_workflow_connection()
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS pet_observation_revision (
            revision_id TEXT PRIMARY KEY,
            observation_key TEXT NOT NULL,
            patient_id TEXT NOT NULL,
            source_id TEXT NOT NULL,
            source_revision_number INTEGER NOT NULL,
            loinc_code TEXT NOT NULL,
            display TEXT NOT NULL,
            value TEXT NOT NULL,
            unit TEXT NOT NULL,
            method_code TEXT,
            device_id TEXT,
            effective_at TEXT NOT NULL,
            received_at TEXT NOT NULL,
            lifecycle TEXT NOT NULL,
            predecessor_revision_id TEXT,
            unit_conversion_json TEXT,
            fhir_resource_id TEXT,
            payload_json TEXT NOT NULL DEFAULT '{}'
        );

        CREATE INDEX IF NOT EXISTS idx_pet_obs_patient_code
            ON pet_observation_revision(patient_id, loinc_code, effective_at);

        CREATE TABLE IF NOT EXISTS pet_baseline_snapshot (
            snapshot_id TEXT PRIMARY KEY,
            patient_id TEXT NOT NULL,
            measurement_code TEXT NOT NULL,
            checkpoint_at TEXT NOT NULL,
            policy_version TEXT NOT NULL,
            content_hash TEXT NOT NULL,
            prior_snapshot_hash TEXT,
            source_revisions_json TEXT NOT NULL,
            result_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            superseded_at TEXT
        );

        CREATE UNIQUE INDEX IF NOT EXISTS idx_pet_snapshot_replay
            ON pet_baseline_snapshot(patient_id, measurement_code, checkpoint_at, policy_version, content_hash);

        CREATE TABLE IF NOT EXISTS pet_timeline_baseline (
            timeline_entry_id TEXT PRIMARY KEY,
            patient_id TEXT NOT NULL,
            snapshot_id TEXT NOT NULL REFERENCES pet_baseline_snapshot(snapshot_id),
            event_time TEXT NOT NULL,
            title TEXT NOT NULL,
            chart_json TEXT NOT NULL,
            synthetic_label TEXT NOT NULL
        );
        """
    )
    db.commit()


def _obs_to_row(obs: VersionedNumericObservation) -> tuple:
    return (
        obs.revision_id,
        obs.observation_key,
        obs.patient_id,
        obs.source_id,
        obs.source_revision_number,
        obs.loinc_code,
        obs.display,
        str(obs.value),
        obs.unit,
        obs.method_code,
        obs.device_id,
        obs.effective_at,
        obs.received_at,
        obs.lifecycle.value,
        obs.predecessor_revision_id,
        json.dumps(obs.unit_conversion, ensure_ascii=True) if obs.unit_conversion else None,
        obs.fhir_resource_id,
        json.dumps(obs.meta or {}, ensure_ascii=True),
    )


def _row_to_obs(row: sqlite3.Row) -> VersionedNumericObservation:
    from decimal import Decimal

    return VersionedNumericObservation(
        revision_id=row["revision_id"],
        observation_key=row["observation_key"],
        patient_id=row["patient_id"],
        source_id=row["source_id"],
        source_revision_number=int(row["source_revision_number"]),
        loinc_code=row["loinc_code"],
        display=row["display"],
        value=Decimal(row["value"]),
        unit=row["unit"],
        method_code=row["method_code"],
        device_id=row["device_id"],
        effective_at=row["effective_at"],
        received_at=row["received_at"],
        lifecycle=ObservationLifecycle(row["lifecycle"]),
        predecessor_revision_id=row["predecessor_revision_id"],
        unit_conversion=json.loads(row["unit_conversion_json"]) if row["unit_conversion_json"] else None,
        fhir_resource_id=row["fhir_resource_id"],
        meta=json.loads(row["payload_json"] or "{}"),
    )


class PetBaselineStore:
    def __init__(self, conn: Optional[sqlite3.Connection] = None) -> None:
        self._conn = conn

    @property
    def conn(self) -> sqlite3.Connection:
        if self._conn is None:
            migrate_pet_schema()
            return get_medx_workflow_connection()
        migrate_pet_schema(self._conn)
        return self._conn

    def upsert_observations(self, observations: Sequence[VersionedNumericObservation]) -> int:
        migrate_pet_schema(self.conn)
        count = 0
        for obs in observations:
            self.conn.execute(
                """
                INSERT OR REPLACE INTO pet_observation_revision
                (revision_id, observation_key, patient_id, source_id, source_revision_number,
                 loinc_code, display, value, unit, method_code, device_id, effective_at,
                 received_at, lifecycle, predecessor_revision_id, unit_conversion_json,
                 fhir_resource_id, payload_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                _obs_to_row(obs),
            )
            count += 1
        self.conn.commit()
        return count

    def list_observations(
        self, *, patient_id: str, measurement_code: Optional[str] = None
    ) -> List[VersionedNumericObservation]:
        migrate_pet_schema(self.conn)
        if measurement_code:
            rows = self.conn.execute(
                """
                SELECT * FROM pet_observation_revision
                WHERE patient_id = ? AND loinc_code = ?
                ORDER BY effective_at, observation_key, source_revision_number
                """,
                (patient_id, measurement_code),
            ).fetchall()
        else:
            rows = self.conn.execute(
                """
                SELECT * FROM pet_observation_revision
                WHERE patient_id = ?
                ORDER BY effective_at, observation_key, source_revision_number
                """,
                (patient_id,),
            ).fetchall()
        return [_row_to_obs(r) for r in rows]

    def get_snapshot_by_hash(
        self, *, patient_id: str, measurement_code: str, content_hash: str
    ) -> Optional[Dict[str, Any]]:
        migrate_pet_schema(self.conn)
        row = self.conn.execute(
            """
            SELECT result_json FROM pet_baseline_snapshot
            WHERE patient_id = ? AND measurement_code = ? AND content_hash = ? AND superseded_at IS NULL
            LIMIT 1
            """,
            (patient_id, measurement_code, content_hash),
        ).fetchone()
        if row is None:
            return None
        return json.loads(row["result_json"])

    def latest_snapshot(
        self, *, patient_id: str, measurement_code: str
    ) -> Optional[PersonalBaselineResult]:
        migrate_pet_schema(self.conn)
        row = self.conn.execute(
            """
            SELECT result_json FROM pet_baseline_snapshot
            WHERE patient_id = ? AND measurement_code = ? AND superseded_at IS NULL
            ORDER BY created_at DESC LIMIT 1
            """,
            (patient_id, measurement_code),
        ).fetchone()
        if row is None:
            return None
        payload = json.loads(row["result_json"])
        return PersonalBaselineResult(
            patient_id=payload["patient_id"],
            measurement_code=payload["measurement_code"],
            checkpoint_at=payload["checkpoint_at"],
            policy_version=payload["policy_version"],
            status=payload["status"],
            abstain_reason=payload.get("abstain_reason"),
            stats=payload.get("stats"),
            series_segments=payload.get("series_segments") or [],
            coverage=payload.get("coverage") or {},
            chart=payload.get("chart") or {},
            excluded=payload.get("excluded_observations") or [],
            source_revisions=payload.get("source_revisions") or [],
            content_hash=payload["content_hash"],
            prior_snapshot_hash=payload.get("prior_snapshot_hash"),
            change_explanation=payload.get("change_explanation"),
        )

    def persist_snapshot(self, result: PersonalBaselineResult) -> str:
        migrate_pet_schema(self.conn)
        snapshot_id = str(uuid.uuid4())
        payload = result.to_dict()
        existing = self.conn.execute(
            """
            SELECT snapshot_id FROM pet_baseline_snapshot
            WHERE patient_id = ? AND measurement_code = ? AND checkpoint_at = ?
              AND policy_version = ? AND content_hash = ?
            """,
            (
                result.patient_id,
                result.measurement_code,
                result.checkpoint_at,
                result.policy_version,
                result.content_hash,
            ),
        ).fetchone()
        if existing:
            return str(existing["snapshot_id"])

        self.conn.execute(
            """
            INSERT INTO pet_baseline_snapshot
            (snapshot_id, patient_id, measurement_code, checkpoint_at, policy_version,
             content_hash, prior_snapshot_hash, source_revisions_json, result_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                snapshot_id,
                result.patient_id,
                result.measurement_code,
                result.checkpoint_at,
                result.policy_version,
                result.content_hash,
                result.prior_snapshot_hash,
                json.dumps(result.source_revisions, ensure_ascii=True),
                json.dumps(payload, ensure_ascii=True),
                _utc_iso(),
            ),
        )
        event_time = result.checkpoint_at
        if result.chart.get("points"):
            event_time = max(p["effective_at"] for p in result.chart["points"])
        title = f"SYNTHETIC Personal baseline — {result.measurement_code}"
        self.conn.execute(
            """
            INSERT INTO pet_timeline_baseline
            (timeline_entry_id, patient_id, snapshot_id, event_time, title, chart_json, synthetic_label)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                f"pet-bl-{snapshot_id[:8]}",
                result.patient_id,
                snapshot_id,
                event_time,
                title,
                json.dumps(result.chart, ensure_ascii=True),
                result.synthetic_label,
            ),
        )
        self.conn.commit()
        return snapshot_id

    def timeline_baselines(self, *, patient_id: str) -> List[Dict[str, Any]]:
        migrate_pet_schema(self.conn)
        rows = self.conn.execute(
            """
            SELECT timeline_entry_id, event_time, title, chart_json, synthetic_label, snapshot_id
            FROM pet_timeline_baseline WHERE patient_id = ?
            ORDER BY event_time DESC
            """,
            (patient_id,),
        ).fetchall()
        out: List[Dict[str, Any]] = []
        for row in rows:
            out.append(
                {
                    "timeline_entry_id": row["timeline_entry_id"],
                    "record_type": "pet_personal_baseline",
                    "title": row["title"],
                    "event_time": row["event_time"],
                    "synthetic_label": row["synthetic_label"],
                    "snapshot_id": row["snapshot_id"],
                    "chart": json.loads(row["chart_json"]),
                }
            )
        return out


@lru_cache(maxsize=1)
def get_pet_baseline_store() -> PetBaselineStore:
    return PetBaselineStore()