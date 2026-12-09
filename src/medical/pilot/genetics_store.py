"""Genomic reinterpretation fixtures persisted for genetics review replay (Prompt 25)."""

from __future__ import annotations

import json
import os
import sqlite3
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.medical.pilot.constants import GENOMIC_V1, GENOMIC_V2


def genetics_db_path() -> str:
    raw = (os.environ.get("S3M_MEDX_GENETICS_DB") or "").strip()
    if raw:
        return raw
    return str(Path("data/medx_pilot_rehearsal/local/genomic_reinterpretation.db"))


class GenomicReinterpretationStore:
    def __init__(self, path: Optional[str] = None) -> None:
        self._path = path or genetics_db_path()
        Path(self._path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self._path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS variant_revisions (
                evidence_revision_id TEXT PRIMARY KEY,
                variant_id TEXT NOT NULL,
                patient_id TEXT NOT NULL,
                curator_release TEXT NOT NULL,
                classification TEXT NOT NULL,
                review_state TEXT NOT NULL,
                payload_json TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS genetics_reviews (
                review_id TEXT PRIMARY KEY,
                evidence_revision_id TEXT NOT NULL,
                decision TEXT NOT NULL,
                reason TEXT NOT NULL
            );
            """
        )

    def reset_all(self) -> None:
        self._conn.executescript("DELETE FROM genetics_reviews; DELETE FROM variant_revisions;")
        self._conn.commit()

    def ingest_revision(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        rev_id = str(payload["evidence_revision_id"])
        self._conn.execute(
            """
            INSERT OR REPLACE INTO variant_revisions (
                evidence_revision_id, variant_id, patient_id, curator_release,
                classification, review_state, payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                rev_id,
                str(payload["variant_id"]),
                str(payload["patient_id"]),
                str(payload["curator_release"]),
                str(payload["classification"]),
                str(payload.get("review_state") or "pending_review"),
                json.dumps(payload, sort_keys=True),
            ),
        )
        self._conn.commit()
        return payload

    def apply_curator_release(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """New curator release supersedes prior revision and forces a fresh genetics review."""
        prior = str(payload.get("prior_evidence_revision_id") or "")
        if prior:
            self._conn.execute(
                "UPDATE variant_revisions SET review_state = 'superseded' WHERE evidence_revision_id = ?",
                (prior,),
            )
        payload = dict(payload)
        payload["review_state"] = "pending_review"
        self.ingest_revision(payload)
        review_id = f"gen-review-{payload['evidence_revision_id']}"
        reason = str(payload.get("review_required_reason") or "curator_release")
        self._conn.execute(
            """
            INSERT INTO genetics_reviews (review_id, evidence_revision_id, decision, reason)
            VALUES (?, ?, 'required', ?)
            """,
            (review_id, str(payload["evidence_revision_id"]), reason),
        )
        self._conn.commit()
        return {
            "prior_revision_id": prior,
            "new_revision_id": payload["evidence_revision_id"],
            "review_required": True,
            "review_id": review_id,
            "why": reason,
            "summary": payload.get("summary"),
        }

    def explain_new_review(self, *, variant_id: str) -> Dict[str, Any]:
        rows = self._conn.execute(
            """
            SELECT * FROM variant_revisions WHERE variant_id = ?
            ORDER BY curator_release ASC
            """,
            (variant_id,),
        ).fetchall()
        revisions: List[Dict[str, Any]] = [dict(r) for r in rows]
        latest = revisions[-1] if revisions else None
        review = None
        if latest is not None:
            review_row = self._conn.execute(
                "SELECT * FROM genetics_reviews WHERE evidence_revision_id = ? ORDER BY review_id DESC LIMIT 1",
                (latest["evidence_revision_id"],),
            ).fetchone()
            review = dict(review_row) if review_row else None
        return {"variant_id": variant_id, "revisions": revisions, "mandatory_review": review}


@lru_cache(maxsize=1)
def get_genetics_store() -> GenomicReinterpretationStore:
    return GenomicReinterpretationStore()


def clear_genetics_store_cache() -> None:
    get_genetics_store.cache_clear()  # type: ignore[attr-defined]


def load_genomic_fixture(which: str = "v1") -> Dict[str, Any]:
    path = GENOMIC_V1 if which == "v1" else GENOMIC_V2
    return json.loads(path.read_text(encoding="utf-8"))