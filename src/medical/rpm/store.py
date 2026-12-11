"""RPM SQLite persistence — synthetic readings, alerts, billing counters, hash-chained audit."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import uuid
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.medical.rpm.devices import NormalizedReading, RegisteredDevice


def _utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _rpm_db_path() -> str:
    override = (os.environ.get("S3M_MEDX_RPM_DB") or "").strip()
    if override:
        return override
    path = Path("data/medical/rpm/rpm_store.db")
    path.parent.mkdir(parents=True, exist_ok=True)
    return str(path)


def migrate_rpm_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS rpm_audit_chain (
            seq INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id TEXT NOT NULL,
            domain TEXT NOT NULL,
            event_type TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            prior_hash TEXT NOT NULL,
            entry_hash TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS rpm_device (
            device_id TEXT PRIMARY KEY,
            patient_id TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS rpm_reading (
            reading_id TEXT PRIMARY KEY,
            patient_id TEXT NOT NULL,
            device_id TEXT NOT NULL,
            loinc TEXT NOT NULL,
            value REAL NOT NULL,
            effective_at TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_rpm_read_patient_loinc
            ON rpm_reading(patient_id, loinc, effective_at);

        CREATE TABLE IF NOT EXISTS rpm_enrollment (
            enrollment_id TEXT PRIMARY KEY,
            patient_id TEXT NOT NULL,
            program_key TEXT NOT NULL,
            program_id TEXT NOT NULL,
            status TEXT NOT NULL,
            owner_actor_id TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(patient_id, program_key)
        );

        CREATE TABLE IF NOT EXISTS rpm_alert (
            alert_id TEXT PRIMARY KEY,
            patient_id TEXT NOT NULL,
            program_key TEXT NOT NULL,
            kind TEXT NOT NULL,
            reading_index INTEGER NOT NULL,
            value REAL NOT NULL,
            detail TEXT NOT NULL,
            status TEXT NOT NULL,
            obligation_id TEXT,
            created_at TEXT NOT NULL,
            dedupe_key TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_rpm_alert_patient_created
            ON rpm_alert(patient_id, created_at);

        CREATE TABLE IF NOT EXISTS rpm_alert_snooze (
            snooze_id TEXT PRIMARY KEY,
            patient_id TEXT NOT NULL,
            program_key TEXT NOT NULL,
            reason TEXT NOT NULL,
            until_at TEXT NOT NULL,
            actor_id TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS rpm_management_minute (
            entry_id TEXT PRIMARY KEY,
            patient_id TEXT NOT NULL,
            minutes INTEGER NOT NULL,
            recorded_at TEXT NOT NULL,
            actor_id TEXT NOT NULL,
            note TEXT NOT NULL DEFAULT ''
        );

        CREATE INDEX IF NOT EXISTS idx_rpm_mgmt_patient
            ON rpm_management_minute(patient_id, recorded_at);
        """
    )
    conn.commit()


class RpmStore:
    def __init__(self, db_path: str | None = None) -> None:
        self._path = db_path or _rpm_db_path()
        Path(self._path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self._path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        migrate_rpm_schema(self._conn)

    def close(self) -> None:
        self._conn.close()

    def append_audit(self, *, domain: str, event_type: str, payload: Dict[str, Any]) -> str:
        prior = self._conn.execute(
            "SELECT entry_hash FROM rpm_audit_chain ORDER BY seq DESC LIMIT 1"
        ).fetchone()
        prior_hash = str(prior[0]) if prior else "0" * 64
        event_id = f"rpm-audit-{uuid.uuid4().hex[:16]}"
        body = json.dumps(payload, sort_keys=True, ensure_ascii=True)
        digest_input = f"{prior_hash}|{domain}|{event_type}|{body}"
        entry_hash = hashlib.sha256(digest_input.encode()).hexdigest()
        created = _utc_iso()
        self._conn.execute(
            """
            INSERT INTO rpm_audit_chain(event_id, domain, event_type, payload_json, prior_hash, entry_hash, created_at)
            VALUES (?,?,?,?,?,?,?)
            """,
            (event_id, domain, event_type, body, prior_hash, entry_hash, created),
        )
        self._conn.commit()
        return event_id

    def upsert_device(self, device: RegisteredDevice) -> RegisteredDevice:
        payload = device.to_fhir_device()
        self._conn.execute(
            """
            INSERT INTO rpm_device(device_id, patient_id, payload_json, created_at)
            VALUES (?,?,?,?)
            ON CONFLICT(device_id) DO UPDATE SET patient_id=excluded.patient_id, payload_json=excluded.payload_json
            """,
            (device.device_id, device.patient_id, json.dumps(payload), _utc_iso()),
        )
        self._conn.commit()
        return device

    def insert_reading(self, reading: NormalizedReading) -> NormalizedReading:
        self._conn.execute(
            """
            INSERT OR IGNORE INTO rpm_reading
            (reading_id, patient_id, device_id, loinc, value, effective_at, payload_json, created_at)
            VALUES (?,?,?,?,?,?,?,?)
            """,
            (
                reading.reading_id,
                reading.patient_id,
                reading.device_id,
                reading.loinc,
                reading.value,
                reading.effective_at,
                json.dumps(reading.to_fhir_observation()),
                _utc_iso(),
            ),
        )
        self._conn.commit()
        return reading

    def list_readings(self, *, patient_id: str, loinc: str) -> List[NormalizedReading]:
        rows = self._conn.execute(
            """
            SELECT payload_json FROM rpm_reading
            WHERE patient_id=? AND loinc=?
            ORDER BY effective_at ASC
            """,
            (patient_id, loinc),
        ).fetchall()
        out: List[NormalizedReading] = []
        for row in rows:
            obs = json.loads(row[0])
            val = float((obs.get("valueQuantity") or {}).get("value"))
            code = ((obs.get("code") or {}).get("coding") or [{}])[0]
            out.append(
                NormalizedReading(
                    reading_id=str(obs.get("id")),
                    patient_id=patient_id,
                    device_id=str((obs.get("device") or {}).get("reference", "")).replace("Device/", ""),
                    loinc=str(code.get("code")),
                    display=str(code.get("display") or ""),
                    value=val,
                    ucum=str((obs.get("valueQuantity") or {}).get("unit") or ""),
                    effective_at=str(obs.get("effectiveDateTime")),
                    received_at=str(obs.get("effectiveDateTime")),
                    source_adapter=None,  # type: ignore[arg-type]
                )
            )
        return out

    def effective_timestamps(self, *, patient_id: str) -> List[str]:
        rows = self._conn.execute(
            "SELECT effective_at FROM rpm_reading WHERE patient_id=? ORDER BY effective_at",
            (patient_id,),
        ).fetchall()
        return [str(r[0]) for r in rows]

    def upsert_enrollment(
        self,
        *,
        patient_id: str,
        program_key: str,
        program_id: str,
        owner_actor_id: str,
        status: str = "active",
        meta: Optional[Dict[str, Any]] = None,
    ) -> str:
        enrollment_id = f"rpm-enr-{uuid.uuid4().hex[:12]}"
        payload = {"meta": meta or {}, "program_id": program_id}
        self._conn.execute(
            """
            INSERT INTO rpm_enrollment
            (enrollment_id, patient_id, program_key, program_id, status, owner_actor_id, payload_json, created_at)
            VALUES (?,?,?,?,?,?,?,?)
            ON CONFLICT(patient_id, program_key) DO UPDATE SET
                status=excluded.status,
                owner_actor_id=excluded.owner_actor_id,
                payload_json=excluded.payload_json
            """,
            (
                enrollment_id,
                patient_id,
                program_key,
                program_id,
                status,
                owner_actor_id,
                json.dumps(payload),
                _utc_iso(),
            ),
        )
        self._conn.commit()
        row = self._conn.execute(
            "SELECT enrollment_id FROM rpm_enrollment WHERE patient_id=? AND program_key=?",
            (patient_id, program_key),
        ).fetchone()
        return str(row[0]) if row else enrollment_id

    def list_enrollments(self, patient_id: str) -> List[Dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT * FROM rpm_enrollment WHERE patient_id=?",
            (patient_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def insert_alert(
        self,
        *,
        patient_id: str,
        program_key: str,
        kind: str,
        reading_index: int,
        value: float,
        detail: str,
        dedupe_key: str,
        obligation_id: Optional[str] = None,
    ) -> str:
        alert_id = f"rpm-alert-{uuid.uuid4().hex[:12]}"
        self._conn.execute(
            """
            INSERT INTO rpm_alert
            (alert_id, patient_id, program_key, kind, reading_index, value, detail, status, obligation_id, created_at, dedupe_key)
            VALUES (?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                alert_id,
                patient_id,
                program_key,
                kind,
                reading_index,
                value,
                detail,
                "open",
                obligation_id,
                _utc_iso(),
                dedupe_key,
            ),
        )
        self._conn.commit()
        return alert_id

    def recent_alert_with_dedupe_key(self, *, patient_id: str, dedupe_key: str, since_iso: str) -> bool:
        row = self._conn.execute(
            """
            SELECT 1 FROM rpm_alert
            WHERE patient_id=? AND dedupe_key=? AND created_at>=?
            LIMIT 1
            """,
            (patient_id, dedupe_key, since_iso),
        ).fetchone()
        return row is not None

    def alerts_today_count(self, *, patient_id: str, day_prefix: str) -> int:
        row = self._conn.execute(
            "SELECT COUNT(*) FROM rpm_alert WHERE patient_id=? AND created_at LIKE ?",
            (patient_id, f"{day_prefix}%"),
        ).fetchone()
        return int(row[0]) if row else 0

    def list_alerts(self, *, patient_id: str, limit: int = 50) -> List[Dict[str, Any]]:
        rows = self._conn.execute(
            """
            SELECT * FROM rpm_alert WHERE patient_id=?
            ORDER BY created_at DESC LIMIT ?
            """,
            (patient_id, limit),
        ).fetchall()
        return [dict(r) for r in rows]

    def active_snooze(self, *, patient_id: str, program_key: str, at_iso: str) -> Optional[Dict[str, Any]]:
        row = self._conn.execute(
            """
            SELECT * FROM rpm_alert_snooze
            WHERE patient_id=? AND program_key=? AND until_at > ?
            ORDER BY until_at DESC LIMIT 1
            """,
            (patient_id, program_key, at_iso),
        ).fetchone()
        return dict(row) if row else None

    def set_snooze(
        self,
        *,
        patient_id: str,
        program_key: str,
        reason: str,
        until_at: str,
        actor_id: str,
    ) -> str:
        snooze_id = f"rpm-snooze-{uuid.uuid4().hex[:10]}"
        self._conn.execute(
            """
            INSERT INTO rpm_alert_snooze(snooze_id, patient_id, program_key, reason, until_at, actor_id, created_at)
            VALUES (?,?,?,?,?,?,?)
            """,
            (snooze_id, patient_id, program_key, reason, until_at, actor_id, _utc_iso()),
        )
        self._conn.commit()
        return snooze_id

    def record_management_minutes(
        self, *, patient_id: str, minutes: int, actor_id: str, recorded_at: str, note: str = ""
    ) -> str:
        if minutes < 1 or minutes > 240:
            raise ValueError("minutes_out_of_range")
        entry_id = f"rpm-mins-{uuid.uuid4().hex[:10]}"
        self._conn.execute(
            """
            INSERT INTO rpm_management_minute(entry_id, patient_id, minutes, recorded_at, actor_id, note)
            VALUES (?,?,?,?,?,?)
            """,
            (entry_id, patient_id, minutes, recorded_at, actor_id, note),
        )
        self._conn.commit()
        return entry_id

    def management_minutes_by_month(self, patient_id: str) -> Dict[str, int]:
        rows = self._conn.execute(
            "SELECT recorded_at, minutes FROM rpm_management_minute WHERE patient_id=?",
            (patient_id,),
        ).fetchall()
        out: Dict[str, int] = {}
        for recorded_at, minutes in rows:
            day = recorded_at[:10]
            mk = day[:7]
            out[mk] = out.get(mk, 0) + int(minutes)
        return out

    def list_devices(self, patient_id: str) -> List[Dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT payload_json FROM rpm_device WHERE patient_id=?",
            (patient_id,),
        ).fetchall()
        return [json.loads(r[0]) for r in rows]


@lru_cache(maxsize=1)
def get_rpm_store() -> RpmStore:
    return RpmStore()


def clear_rpm_store_cache() -> None:
    get_rpm_store.cache_clear()
