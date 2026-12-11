"""SQLite persistence for PGx phenotypes and review tasks (runtime under data/medical/pgx/)."""

from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from threading import RLock
from typing import Iterator, List, Optional

from src.medical.pgx.models import PgxPatientProfile, PgxPhenotype, PgxReviewTask


def _db_path(override: Optional[str] = None) -> str:
    env = (os.environ.get("S3M_MEDX_PGX_DB") or "").strip()
    if override:
        return override
    if env:
        return env
    parent = os.path.join("data", "medical", "pgx")
    os.makedirs(parent, exist_ok=True)
    return os.path.join(parent, "store.db")


class PgxStore:
    def __init__(self, db_path: Optional[str] = None) -> None:
        self._path = _db_path(db_path)
        self._lock = RLock()
        if self._path != ":memory:":
            parent = os.path.dirname(self._path)
            if parent:
                os.makedirs(parent, exist_ok=True)
        self._conn = sqlite3.connect(self._path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._migrate()

    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            yield self._conn
            self._conn.commit()

    def _migrate(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS pgx_patient (
                patient_ref TEXT PRIMARY KEY,
                profile_json TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS pgx_review_task (
                task_id TEXT PRIMARY KEY,
                patient_ref TEXT NOT NULL,
                body TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_pgx_review_patient ON pgx_review_task(patient_ref);
            """
        )

    def save_profile(self, profile: PgxPatientProfile) -> None:
        with self._tx():
            self._conn.execute(
                "INSERT OR REPLACE INTO pgx_patient(patient_ref, profile_json) VALUES (?,?)",
                (profile.patient_ref, profile.model_dump_json()),
            )
            for task in profile.review_tasks:
                self._conn.execute(
                    "INSERT OR REPLACE INTO pgx_review_task(task_id, patient_ref, body) VALUES (?,?,?)",
                    (task.task_id, profile.patient_ref, task.model_dump_json()),
                )

    def get_profile(self, patient_ref: str) -> Optional[PgxPatientProfile]:
        row = self._conn.execute(
            "SELECT profile_json FROM pgx_patient WHERE patient_ref=?",
            (patient_ref,),
        ).fetchone()
        if row is None:
            return None
        return PgxPatientProfile.model_validate_json(row["profile_json"])

    def list_review_tasks(self, patient_ref: str) -> List[PgxReviewTask]:
        rows = self._conn.execute(
            "SELECT body FROM pgx_review_task WHERE patient_ref=? ORDER BY task_id",
            (patient_ref,),
        ).fetchall()
        return [PgxReviewTask.model_validate_json(r["body"]) for r in rows]

    def upsert_lab_phenotypes(self, patient_ref: str, phenotypes: List[PgxPhenotype]) -> PgxPatientProfile:
        existing = self.get_profile(patient_ref)
        lab_existing = [p for p in (existing.phenotypes if existing else []) if p.called_by.value == "lab"]
        lab_by_gene = {p.gene: p for p in lab_existing}
        for p in phenotypes:
            lab_by_gene[p.gene] = p
        merged = list(lab_by_gene.values())
        pharm = [p for p in (existing.phenotypes if existing else []) if p.called_by.value == "pharmcat"]
        profile = PgxPatientProfile(
            patient_ref=patient_ref,
            phenotypes=merged + pharm,
            review_tasks=existing.review_tasks if existing else [],
        )
        self.save_profile(profile)
        return profile

    def upsert_pharmcat_phenotypes(self, patient_ref: str, phenotypes: List[PgxPhenotype]) -> PgxPatientProfile:
        existing = self.get_profile(patient_ref)
        lab = [p for p in (existing.phenotypes if existing else []) if p.called_by.value == "lab"]
        profile = PgxPatientProfile(
            patient_ref=patient_ref,
            phenotypes=lab + phenotypes,
            review_tasks=existing.review_tasks if existing else [],
        )
        self.save_profile(profile)
        return profile

    def save_review_tasks(self, patient_ref: str, tasks: List[PgxReviewTask], phenotypes: List[PgxPhenotype]) -> None:
        profile = PgxPatientProfile(patient_ref=patient_ref, phenotypes=phenotypes, review_tasks=tasks)
        self.save_profile(profile)
