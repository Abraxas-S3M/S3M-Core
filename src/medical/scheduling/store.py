"""SQLite persistence for schedules, slots, appointments, and waitlists."""

from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Iterator, List, Optional

from src.medical.scheduling.models import (
    AppointmentRecord,
    AvailabilityTemplate,
    ScheduleRecord,
    SlotRecord,
    SlotStatus,
    WaitlistEntry,
    WaitlistStatus,
)


def _utc_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def resolve_scheduling_db_path() -> str:
    override = (os.environ.get("S3M_MEDX_SCHEDULING_DB") or "").strip()
    if override:
        return override
    path = Path("data/medical/scheduling/scheduling_store.db")
    path.parent.mkdir(parents=True, exist_ok=True)
    return str(path)


def migrate_scheduling_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS schedule_row (
            schedule_id TEXT PRIMARY KEY,
            tenant_id TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS availability_template (
            template_id TEXT PRIMARY KEY,
            schedule_id TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS slot_row (
            slot_id TEXT PRIMARY KEY,
            schedule_id TEXT NOT NULL,
            start_at TEXT NOT NULL,
            end_at TEXT NOT NULL,
            status TEXT NOT NULL,
            appointment_id TEXT,
            payload_json TEXT NOT NULL,
            UNIQUE(schedule_id, start_at, end_at)
        );

        CREATE INDEX IF NOT EXISTS idx_slot_schedule_time
            ON slot_row(schedule_id, start_at);

        CREATE TABLE IF NOT EXISTS appointment_row (
            appointment_id TEXT PRIMARY KEY,
            slot_id TEXT NOT NULL UNIQUE,
            patient_id TEXT NOT NULL,
            status TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_appt_patient
            ON appointment_row(patient_id, created_at);

        CREATE TABLE IF NOT EXISTS waitlist_row (
            entry_id TEXT PRIMARY KEY,
            schedule_id TEXT NOT NULL,
            patient_id TEXT NOT NULL,
            position INTEGER NOT NULL,
            status TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_waitlist_schedule_pos
            ON waitlist_row(schedule_id, position, created_at);

        CREATE TABLE IF NOT EXISTS patient_interaction_cache (
            patient_id TEXT PRIMARY KEY,
            findings_json TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        """
    )
    conn.commit()


class SchedulingStore:
    def __init__(self, db_path: str | None = None) -> None:
        self.db_path = db_path or resolve_scheduling_db_path()

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        try:
            migrate_scheduling_schema(conn)
            yield conn
            conn.commit()
        finally:
            conn.close()

    def save_schedule(self, schedule: ScheduleRecord) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO schedule_row (schedule_id, tenant_id, payload_json, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (schedule.schedule_id, schedule.tenant_id, schedule.model_dump_json(), _utc_iso()),
            )

    def get_schedule(self, schedule_id: str) -> Optional[ScheduleRecord]:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT payload_json FROM schedule_row WHERE schedule_id = ?", (schedule_id,)
            ).fetchone()
        if row is None:
            return None
        return ScheduleRecord.model_validate_json(str(row["payload_json"]))

    def save_template(self, template: AvailabilityTemplate) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO availability_template (template_id, schedule_id, payload_json, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (template.template_id, template.schedule_id, template.model_dump_json(), _utc_iso()),
            )

    def list_templates(self, schedule_id: str) -> List[AvailabilityTemplate]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT payload_json FROM availability_template WHERE schedule_id = ? ORDER BY created_at",
                (schedule_id,),
            ).fetchall()
        return [AvailabilityTemplate.model_validate_json(str(r["payload_json"])) for r in rows]

    def upsert_slots(self, slots: List[SlotRecord]) -> int:
        if not slots:
            return 0
        inserted = 0
        with self._conn() as conn:
            for slot in slots:
                try:
                    conn.execute(
                        """
                        INSERT INTO slot_row
                            (slot_id, schedule_id, start_at, end_at, status, appointment_id, payload_json)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            slot.slot_id,
                            slot.schedule_id,
                            slot.start,
                            slot.end,
                            slot.status.value,
                            slot.appointment_id,
                            slot.model_dump_json(),
                        ),
                    )
                    inserted += 1
                except sqlite3.IntegrityError:
                    continue
        return inserted

    def get_slot(self, slot_id: str) -> Optional[SlotRecord]:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT payload_json FROM slot_row WHERE slot_id = ?", (slot_id,)
            ).fetchone()
        if row is None:
            return None
        return SlotRecord.model_validate_json(str(row["payload_json"]))

    def get_slot_for_update(self, conn: sqlite3.Connection, slot_id: str) -> Optional[SlotRecord]:
        row = conn.execute(
            "SELECT payload_json FROM slot_row WHERE slot_id = ?", (slot_id,)
        ).fetchone()
        if row is None:
            return None
        return SlotRecord.model_validate_json(str(row["payload_json"]))

    def update_slot(self, conn: sqlite3.Connection, slot: SlotRecord) -> None:
        conn.execute(
            """
            UPDATE slot_row SET status = ?, appointment_id = ?, payload_json = ?
            WHERE slot_id = ?
            """,
            (slot.status.value, slot.appointment_id, slot.model_dump_json(), slot.slot_id),
        )

    def list_free_slots(self, schedule_id: str, *, start_after: str = "") -> List[SlotRecord]:
        with self._conn() as conn:
            if start_after:
                rows = conn.execute(
                    """
                    SELECT payload_json FROM slot_row
                    WHERE schedule_id = ? AND status = ? AND start_at >= ?
                    ORDER BY start_at
                    """,
                    (schedule_id, SlotStatus.FREE.value, start_after),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT payload_json FROM slot_row
                    WHERE schedule_id = ? AND status = ?
                    ORDER BY start_at
                    """,
                    (schedule_id, SlotStatus.FREE.value),
                ).fetchall()
        return [SlotRecord.model_validate_json(str(r["payload_json"])) for r in rows]

    def save_appointment(self, conn: sqlite3.Connection, appointment: AppointmentRecord) -> None:
        conn.execute(
            """
            INSERT INTO appointment_row
                (appointment_id, slot_id, patient_id, status, payload_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                appointment.appointment_id,
                appointment.slot_id,
                appointment.patient_id,
                appointment.status.value,
                appointment.model_dump_json(),
                _utc_iso(),
            ),
        )

    def update_appointment(self, appointment: AppointmentRecord) -> None:
        with self._conn() as conn:
            self.update_appointment_conn(conn, appointment)

    def update_appointment_conn(self, conn: sqlite3.Connection, appointment: AppointmentRecord) -> None:
        conn.execute(
            """
            UPDATE appointment_row SET status = ?, payload_json = ?
            WHERE appointment_id = ?
            """,
            (appointment.status.value, appointment.model_dump_json(), appointment.appointment_id),
        )

    def get_appointment(self, appointment_id: str) -> Optional[AppointmentRecord]:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT payload_json FROM appointment_row WHERE appointment_id = ?",
                (appointment_id,),
            ).fetchone()
        if row is None:
            return None
        return AppointmentRecord.model_validate_json(str(row["payload_json"]))

    def save_waitlist(self, entry: WaitlistEntry) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO waitlist_row
                    (entry_id, schedule_id, patient_id, position, status, payload_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    entry.entry_id,
                    entry.schedule_id,
                    entry.patient_id,
                    entry.position,
                    entry.status.value,
                    entry.model_dump_json(),
                    entry.created_at,
                ),
            )

    def list_waitlist(self, schedule_id: str) -> List[WaitlistEntry]:
        with self._conn() as conn:
            rows = conn.execute(
                """
                SELECT payload_json FROM waitlist_row
                WHERE schedule_id = ? AND status IN (?, ?)
                ORDER BY position, created_at
                """,
                (schedule_id, WaitlistStatus.ACTIVE.value, WaitlistStatus.OFFERED.value),
            ).fetchall()
        return [WaitlistEntry.model_validate_json(str(r["payload_json"])) for r in rows]

    def next_waitlist_position(self, schedule_id: str) -> int:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT COALESCE(MAX(position), 0) AS max_pos FROM waitlist_row WHERE schedule_id = ?",
                (schedule_id,),
            ).fetchone()
        return int(row["max_pos"]) + 1 if row else 1

    def list_schedules_for_practitioner(self, practitioner_id: str) -> List[ScheduleRecord]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT payload_json FROM schedule_row ORDER BY created_at",
            ).fetchall()
        out: List[ScheduleRecord] = []
        for row in rows:
            sched = ScheduleRecord.model_validate_json(str(row["payload_json"]))
            if sched.practitioner_id == practitioner_id:
                out.append(sched)
        return out

    def list_appointments_for_patient(self, patient_id: str) -> List[AppointmentRecord]:
        pid = (patient_id or "").strip()
        with self._conn() as conn:
            rows = conn.execute(
                """
                SELECT payload_json FROM appointment_row
                ORDER BY created_at
                """,
            ).fetchall()
        out: List[AppointmentRecord] = []
        for row in rows:
            appt = AppointmentRecord.model_validate_json(str(row["payload_json"]))
            if appt.patient_id != pid:
                continue
            out.append(appt)
        out.sort(key=lambda a: a.start)
        return out

    def list_appointments_for_practitioner_between(
        self,
        practitioner_id: str,
        *,
        start_iso: str,
        end_iso: str,
    ) -> List[AppointmentRecord]:
        with self._conn() as conn:
            rows = conn.execute(
                """
                SELECT payload_json FROM appointment_row
                ORDER BY created_at
                """,
            ).fetchall()
        out: List[AppointmentRecord] = []
        for row in rows:
            appt = AppointmentRecord.model_validate_json(str(row["payload_json"]))
            if appt.practitioner_id != practitioner_id:
                continue
            if appt.start < start_iso or appt.start > end_iso:
                continue
            out.append(appt)
        out.sort(key=lambda a: a.start)
        return out

    def save_interaction_cache(self, *, patient_id: str, findings: list[dict]) -> None:
        import json

        with self._conn() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO patient_interaction_cache (patient_id, findings_json, updated_at)
                VALUES (?, ?, ?)
                """,
                (patient_id, json.dumps(findings, ensure_ascii=True), _utc_iso()),
            )

    def get_interaction_cache(self, patient_id: str) -> list[dict]:
        import json

        with self._conn() as conn:
            row = conn.execute(
                "SELECT findings_json FROM patient_interaction_cache WHERE patient_id = ?",
                (patient_id,),
            ).fetchone()
        if row is None:
            return []
        try:
            loaded = json.loads(str(row["findings_json"]))
        except json.JSONDecodeError:
            return []
        return loaded if isinstance(loaded, list) else []


@lru_cache(maxsize=1)
def get_scheduling_store() -> SchedulingStore:
    return SchedulingStore()


def reset_scheduling_store_cache() -> None:
    get_scheduling_store.cache_clear()
