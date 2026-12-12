"""SQLite store for operator-loaded HPO/Mondo/Orphanet slices (MX-52)."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_DEFAULT_DB = Path("data/medical/disease_knowledge/store.db")


class DiseaseKnowledgeStore:
    def __init__(self, db_path: str | Path | None = None) -> None:
        self.db_path = Path(db_path or _DEFAULT_DB)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS diseases (
                    disease_id TEXT PRIMARY KEY,
                    orpha_id TEXT,
                    label TEXT NOT NULL,
                    pretest_rare REAL NOT NULL,
                    icd11 TEXT,
                    icd10 TEXT,
                    genes_json TEXT NOT NULL DEFAULT '[]'
                );
                CREATE TABLE IF NOT EXISTS phenotypes (
                    hpo_id TEXT PRIMARY KEY,
                    label TEXT NOT NULL,
                    parent_id TEXT,
                    ic REAL
                );
                CREATE TABLE IF NOT EXISTS disease_phenotypes (
                    disease_id TEXT NOT NULL,
                    hpo_id TEXT NOT NULL,
                    frequency TEXT,
                    PRIMARY KEY (disease_id, hpo_id)
                );
                CREATE TABLE IF NOT EXISTS symptom_map (
                    phrase TEXT PRIMARY KEY,
                    hpo_id TEXT NOT NULL
                );
                """
            )

    def clear_all(self) -> None:
        with self._connect() as conn:
            for table in ("disease_phenotypes", "diseases", "phenotypes", "symptom_map"):
                conn.execute(f"DELETE FROM {table}")

    def insert_disease(
        self,
        *,
        disease_id: str,
        label: str,
        pretest_rare: float,
        orpha_id: str | None = None,
        icd11: str | None = None,
        icd10: str | None = None,
        genes: List[str] | None = None,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO diseases
                (disease_id, orpha_id, label, pretest_rare, icd11, icd10, genes_json)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    disease_id,
                    orpha_id,
                    label,
                    pretest_rare,
                    icd11,
                    icd10,
                    json.dumps(genes or []),
                ),
            )

    def insert_phenotype(self, *, hpo_id: str, label: str, parent_id: str | None, ic: float) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO phenotypes (hpo_id, label, parent_id, ic) VALUES (?, ?, ?, ?)",
                (hpo_id, label, parent_id, ic),
            )

    def link_disease_phenotype(self, *, disease_id: str, hpo_id: str, frequency: str = "") -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO disease_phenotypes (disease_id, hpo_id, frequency) VALUES (?, ?, ?)",
                (disease_id, hpo_id, frequency),
            )

    def insert_symptom_map(self, phrase: str, hpo_id: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO symptom_map (phrase, hpo_id) VALUES (?, ?)",
                (phrase.strip().lower(), hpo_id),
            )

    def disease_count(self) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS c FROM diseases").fetchone()
            return int(row["c"]) if row else 0

    def phenotype_count(self) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS c FROM phenotypes").fetchone()
            return int(row["c"]) if row else 0

    def list_diseases(self) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM diseases ORDER BY disease_id").fetchall()
            return [dict(r) for r in rows]

    def phenotypes_for_disease(self, disease_id: str) -> List[Tuple[str, str]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT dp.hpo_id, p.label
                FROM disease_phenotypes dp
                JOIN phenotypes p ON p.hpo_id = dp.hpo_id
                WHERE dp.disease_id = ?
                """,
                (disease_id,),
            ).fetchall()
            return [(str(r["hpo_id"]), str(r["label"])) for r in rows]

    def phenotype_ic(self, hpo_id: str) -> float:
        with self._connect() as conn:
            row = conn.execute("SELECT ic FROM phenotypes WHERE hpo_id = ?", (hpo_id,)).fetchone()
            return float(row["ic"]) if row and row["ic"] is not None else 0.0

    def phenotype_row(self, hpo_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM phenotypes WHERE hpo_id = ?", (hpo_id,)).fetchone()
            return dict(row) if row else None

    def map_symptom_phrase(self, phrase: str) -> Optional[str]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT hpo_id FROM symptom_map WHERE phrase = ?",
                (phrase.strip().lower(),),
            ).fetchone()
            return str(row["hpo_id"]) if row else None
