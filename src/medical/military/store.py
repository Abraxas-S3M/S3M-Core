"""SQLite store for synthetic military health rehearsal data (runtime under data/medical/)."""

from __future__ import annotations

import json
import os
import sqlite3
import uuid
from functools import lru_cache
from pathlib import Path
from typing import List, Optional

from src.medical.military.medical_board import build_packet, sample_citation
from src.medical.military.models import (
    ExposureEvent,
    FunctionalLimitRef,
    MedicalBoardCondition,
    MedicalBoardPacket,
    MemberReadinessRow,
    TimelineEntry,
)
from src.medical.military.exposure import validate_exposure_source


def _db_path() -> str:
    override = (os.environ.get("S3M_MEDX_MILITARY_DB") or "").strip()
    if override:
        return override
    path = Path("data/medical/military/store.db")
    path.parent.mkdir(parents=True, exist_ok=True)
    return str(path)


def migrate(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS military_exposure (
            event_id TEXT PRIMARY KEY,
            patient_ref TEXT NOT NULL,
            payload_json TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_military_exposure_patient
            ON military_exposure(patient_ref);

        CREATE TABLE IF NOT EXISTS military_member_readiness (
            member_id TEXT PRIMARY KEY,
            unit_id TEXT NOT NULL,
            payload_json TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_military_readiness_unit ON military_member_readiness(unit_id);

        CREATE TABLE IF NOT EXISTS military_board_packet (
            packet_id TEXT PRIMARY KEY,
            patient_ref TEXT NOT NULL,
            payload_json TEXT NOT NULL
        );
        """
    )


class MilitaryStore:
    def __init__(self, db_path: str | None = None) -> None:
        self.db_path = db_path or _db_path()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        migrate(conn)
        return conn

    def seed_synthetic_fixtures(self) -> None:
        """Idempotent synthetic rows for unit tests and demo rehearsal."""
        if self.list_exposures("syn-member-alpha"):
            return
        self.put_exposure(
            ExposureEvent(
                event_id="exp-burn-001",
                location="SYN-LZ-ALPHA",
                period_start="2021-03-01",
                period_end="2021-09-30",
                agent_class="combustion_byproduct",
                source="iler_export",
                confidence=0.82,
            ),
            patient_ref="syn-member-alpha",
        )
        self.put_member_readiness(
            MemberReadinessRow(
                member_id=f"syn-m-{i:02d}",
                unit_id="unit-bravo",
                overdue_screenings=1 if i % 3 == 0 else 0,
                profile_limited=1 if i < 3 else 0,
                immunization_overdue=1 if i % 4 == 0 else 0,
                dental_overdue=1 if i % 5 == 0 else 0,
                diagnosis_codes=[f"Z00.{i}"],
            )
            for i in range(1, 16)
        )
        self.put_member_readiness(
            [
                MemberReadinessRow(
                    member_id="syn-m-small-01",
                    unit_id="unit-charlie",
                    overdue_screenings=1,
                    diagnosis_codes=["R07.9"],
                )
            ]
        )
        timeline = [
            TimelineEntry(
                entry_id="tl-001",
                kind="deployment",
                occurred_at="2021-03-01",
                summary="Synthetic deployment window (no PHI).",
                citations=[
                    sample_citation(
                        "cite-tl-001",
                        source_type="occupational_record",
                        source_ref="syn-occ-001",
                        label="Posted occupational log excerpt (synthetic).",
                    )
                ],
            )
        ]
        exposures = self.list_exposures("syn-member-alpha")
        conditions = [
            MedicalBoardCondition(
                condition_id="cond-001",
                code_system="ICD-10-CM",
                code="J45.909",
                display="Synthetic asthma board placeholder",
                citations=[
                    sample_citation(
                        "cite-cond-001",
                        source_type="clinical_note",
                        source_ref="syn-note-001",
                        label="Pulmonary clinic note (synthetic).",
                    )
                ],
            )
        ]
        limits = [
            FunctionalLimitRef(
                limit_id="lim-001",
                domain="respiratory",
                description="No sustained heavy exertion pending pulmonology review.",
                citations=[
                    sample_citation(
                        "cite-lim-001",
                        source_type="profile",
                        source_ref="syn-profile-001",
                        label="Temporary profile extract (synthetic).",
                    )
                ],
            )
        ]
        packet = build_packet(
            packet_id="board-syn-alpha",
            patient_ref="syn-member-alpha",
            timeline=timeline,
            exposures=exposures,
            conditions=conditions,
            functional_limits=limits,
        )
        self.put_board_packet(packet)

    def put_exposure(self, event: ExposureEvent, *, patient_ref: str) -> None:
        validate_exposure_source(event.source)
        payload = event.model_dump()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO military_exposure (event_id, patient_ref, payload_json)
                VALUES (?, ?, ?)
                """,
                (event.event_id, patient_ref, json.dumps(payload, sort_keys=True)),
            )
            conn.commit()

    def list_exposures(self, patient_ref: str) -> List[ExposureEvent]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT payload_json FROM military_exposure WHERE patient_ref = ? ORDER BY event_id",
                (patient_ref,),
            ).fetchall()
        out: List[ExposureEvent] = []
        for row in rows:
            data = json.loads(row["payload_json"])
            out.append(ExposureEvent.model_validate(data))
        return out

    def put_member_readiness(self, rows: List[MemberReadinessRow]) -> None:
        with self._connect() as conn:
            for row in rows:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO military_member_readiness (member_id, unit_id, payload_json)
                    VALUES (?, ?, ?)
                    """,
                    (row.member_id, row.unit_id, json.dumps(row.model_dump(), sort_keys=True)),
                )
            conn.commit()

    def members_for_unit(self, unit_id: str) -> List[MemberReadinessRow]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT payload_json FROM military_member_readiness WHERE unit_id = ? ORDER BY member_id",
                (unit_id,),
            ).fetchall()
        return [MemberReadinessRow.model_validate(json.loads(r["payload_json"])) for r in rows]

    def put_board_packet(self, packet: MedicalBoardPacket) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO military_board_packet (packet_id, patient_ref, payload_json)
                VALUES (?, ?, ?)
                """,
                (packet.packet_id, packet.patient_ref, json.dumps(packet.model_dump(), sort_keys=True)),
            )
            conn.commit()

    def get_board_packet(self, packet_id: str) -> Optional[MedicalBoardPacket]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT payload_json FROM military_board_packet WHERE packet_id = ?",
                (packet_id,),
            ).fetchone()
        if not row:
            return None
        return MedicalBoardPacket.model_validate(json.loads(row["payload_json"]))

    def register_exposure_event(self, patient_ref: str, event: ExposureEvent) -> ExposureEvent:
        self.put_exposure(event, patient_ref=patient_ref)
        return event

    def new_event_id(self) -> str:
        return f"exp-{uuid.uuid4().hex[:12]}"


@lru_cache(maxsize=1)
def get_military_store() -> MilitaryStore:
    store = MilitaryStore()
    store.seed_synthetic_fixtures()
    return store
