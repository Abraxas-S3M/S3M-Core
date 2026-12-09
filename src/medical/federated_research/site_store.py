"""Per-site SQLite store — grants, synthetic cohort rows, and local query audit."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional


_SCHEMA = """
CREATE TABLE IF NOT EXISTS research_grants (
    grant_id TEXT PRIMARY KEY,
    site_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    cohort_id TEXT NOT NULL,
    cohort_revision TEXT NOT NULL,
    template_ids_json TEXT NOT NULL,
    outcome_definition_version TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS synthetic_cohort_members (
    patient_token TEXT PRIMARY KEY,
    index_nodule_imaging INTEGER NOT NULL,
    followup_window_open INTEGER NOT NULL,
    outcome_observed INTEGER NOT NULL DEFAULT 0,
    days_to_followup REAL,
    not_yet_due INTEGER NOT NULL DEFAULT 0,
    follow_up_incomplete INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS site_query_audit (
    audit_id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT NOT NULL,
    template_id TEXT NOT NULL,
    query_fingerprint TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS site_config (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL
);
"""


@dataclass
class SiteGrant:
    grant_id: str
    site_id: str
    tenant_id: str
    actor_id: str
    cohort_id: str
    cohort_revision: str
    template_ids: List[str]
    outcome_definition_version: str
    active: bool


class FederatedSiteStore:
    def __init__(self, db_path: Path) -> None:
        self._path = db_path
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(_SCHEMA)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self._path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def set_config(self, key: str, value: Dict[str, Any]) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO site_config(key, value_json) VALUES (?, ?)",
                (key, json.dumps(value)),
            )

    def get_config(self, key: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute("SELECT value_json FROM site_config WHERE key = ?", (key,)).fetchone()
        if row is None:
            return None
        return json.loads(str(row["value_json"]))

    def upsert_grant(self, grant: SiteGrant) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO research_grants(
                    grant_id, site_id, tenant_id, actor_id, cohort_id, cohort_revision,
                    template_ids_json, outcome_definition_version, active
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    grant.grant_id,
                    grant.site_id,
                    grant.tenant_id,
                    grant.actor_id,
                    grant.cohort_id,
                    grant.cohort_revision,
                    json.dumps(grant.template_ids),
                    grant.outcome_definition_version,
                    1 if grant.active else 0,
                ),
            )

    def get_grant(self, grant_id: str) -> Optional[SiteGrant]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM research_grants WHERE grant_id = ?", (grant_id,)).fetchone()
        if row is None:
            return None
        return SiteGrant(
            grant_id=str(row["grant_id"]),
            site_id=str(row["site_id"]),
            tenant_id=str(row["tenant_id"]),
            actor_id=str(row["actor_id"]),
            cohort_id=str(row["cohort_id"]),
            cohort_revision=str(row["cohort_revision"]),
            template_ids=json.loads(str(row["template_ids_json"])),
            outcome_definition_version=str(row["outcome_definition_version"]),
            active=bool(row["active"]),
        )

    def replace_synthetic_members(self, rows: List[Dict[str, Any]]) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM synthetic_cohort_members")
            for row in rows:
                conn.execute(
                    """
                    INSERT INTO synthetic_cohort_members(
                        patient_token, index_nodule_imaging, followup_window_open,
                        outcome_observed, days_to_followup, not_yet_due, follow_up_incomplete
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        row["patient_token"],
                        int(row["index_nodule_imaging"]),
                        int(row["followup_window_open"]),
                        int(row.get("outcome_observed") or 0),
                        row.get("days_to_followup"),
                        int(row.get("not_yet_due") or 0),
                        int(row.get("follow_up_incomplete") or 0),
                    ),
                )

    def cohort_metrics(self) -> Dict[str, Any]:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT
                    COUNT(*) AS eligible,
                    SUM(outcome_observed) AS observed,
                    SUM(not_yet_due) AS not_yet_due,
                    SUM(follow_up_incomplete) AS follow_up_incomplete,
                    AVG(CASE WHEN outcome_observed = 1 THEN days_to_followup END) AS mean_days
                FROM synthetic_cohort_members
                WHERE index_nodule_imaging = 1 AND followup_window_open = 1
                """
            ).fetchone()
        return {
            "eligible": int(row["eligible"] or 0),
            "observed": int(row["observed"] or 0),
            "not_yet_due": int(row["not_yet_due"] or 0),
            "follow_up_incomplete": int(row["follow_up_incomplete"] or 0),
            "mean_days": float(row["mean_days"]) if row["mean_days"] is not None else None,
            "patient_tokens": self._patient_tokens_eligible(),
        }

    def _patient_tokens_eligible(self) -> List[str]:
        """Local-only row identifiers — never export outside site executor."""
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT patient_token FROM synthetic_cohort_members
                WHERE index_nodule_imaging = 1 AND followup_window_open = 1
                """
            ).fetchall()
        return [str(r["patient_token"]) for r in rows]

    def record_query_audit(self, *, run_id: str, template_id: str, fingerprint: str, status: str, created_at: str) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO site_query_audit(run_id, template_id, query_fingerprint, status, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (run_id, template_id, fingerprint, status, created_at),
            )

    def equivalent_query_count(self, *, run_id: str, fingerprint: str) -> int:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT COUNT(*) AS c FROM site_query_audit
                WHERE run_id = ? AND query_fingerprint = ?
                """,
                (run_id, fingerprint),
            ).fetchone()
        return int(row["c"] or 0)