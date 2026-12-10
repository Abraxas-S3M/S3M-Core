"""Persist operational episodes and scorecard run history for synthetic imaging service line."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.medical.imaging_operational.models import OperationalEpisode


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


class ImagingOperationalStore:
    def __init__(self, db_path: Path) -> None:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(db_path))
        self._conn.row_factory = sqlite3.Row
        self._migrate()

    def close(self) -> None:
        self._conn.close()

    def _migrate(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS operational_episode (
                episode_id TEXT PRIMARY KEY,
                service_line_id TEXT NOT NULL,
                care_team_id TEXT NOT NULL,
                snapshot_at TEXT NOT NULL,
                body_json TEXT NOT NULL,
                provenance TEXT NOT NULL,
                ingested_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS scorecard_run (
                run_id TEXT PRIMARY KEY,
                service_line_id TEXT NOT NULL,
                care_team_id TEXT NOT NULL,
                snapshot_at TEXT NOT NULL,
                policy_version TEXT NOT NULL,
                body_json TEXT NOT NULL,
                simulation_label TEXT,
                superseded_by TEXT,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_episode_team ON operational_episode(care_team_id, snapshot_at);
            CREATE INDEX IF NOT EXISTS idx_scorecard_team ON scorecard_run(care_team_id, created_at);
            """
        )
        self._conn.commit()

    def upsert_episodes(self, episodes: List[OperationalEpisode]) -> int:
        now = _utc_now()
        count = 0
        for ep in episodes:
            self._conn.execute(
                """
                INSERT INTO operational_episode
                (episode_id, service_line_id, care_team_id, snapshot_at, body_json, provenance, ingested_at)
                VALUES (?,?,?,?,?,?,?)
                ON CONFLICT(episode_id) DO UPDATE SET
                  body_json=excluded.body_json,
                  snapshot_at=excluded.snapshot_at,
                  ingested_at=excluded.ingested_at;
                """,
                (
                    ep.episode_id,
                    ep.service_line_id,
                    ep.care_team_id,
                    ep.snapshot_at,
                    json.dumps(ep.to_dict(), sort_keys=True),
                    ep.provenance,
                    now,
                ),
            )
            count += 1
        self._conn.commit()
        return count

    def list_episodes(
        self,
        *,
        service_line_id: str,
        care_team_id: Optional[str] = None,
        snapshot_at: Optional[str] = None,
    ) -> List[OperationalEpisode]:
        clauses = ["service_line_id = ?"]
        params: List[Any] = [service_line_id]
        if care_team_id:
            clauses.append("care_team_id = ?")
            params.append(care_team_id)
        if snapshot_at:
            clauses.append("snapshot_at = ?")
            params.append(snapshot_at)
        sql = f"SELECT body_json FROM operational_episode WHERE {' AND '.join(clauses)} ORDER BY episode_id;"
        rows = self._conn.execute(sql, params).fetchall()
        return [_episode_from_json(r["body_json"]) for r in rows]

    def save_scorecard_run(
        self,
        body: Dict[str, Any],
        *,
        simulation_label: Optional[str] = None,
        supersede_run_id: Optional[str] = None,
    ) -> str:
        run_id = str(body.get("run_id") or f"op-score-{uuid.uuid4().hex[:12]}")
        body["run_id"] = run_id
        now = _utc_now()
        self._conn.execute(
            """
            INSERT INTO scorecard_run
            (run_id, service_line_id, care_team_id, snapshot_at, policy_version, body_json,
             simulation_label, superseded_by, created_at)
            VALUES (?,?,?,?,?,?,NULL,?,?);
            """,
            (
                run_id,
                body.get("service_line_id"),
                body.get("care_team_id"),
                body.get("snapshot_at"),
                body.get("policy_version"),
                json.dumps(body, sort_keys=True),
                simulation_label,
                now,
            ),
        )
        if supersede_run_id:
            self._conn.execute(
                "UPDATE scorecard_run SET superseded_by=? WHERE run_id=?;",
                (run_id, supersede_run_id),
            )
        self._conn.commit()
        return run_id

    def get_scorecard_run(self, run_id: str) -> Optional[Dict[str, Any]]:
        row = self._conn.execute(
            "SELECT body_json, superseded_by FROM scorecard_run WHERE run_id=?;",
            (run_id,),
        ).fetchone()
        if not row:
            return None
        body = json.loads(row["body_json"])
        body["superseded_by"] = row["superseded_by"]
        return body

    def list_scorecard_runs(self, *, care_team_id: str, include_superseded: bool = True) -> List[Dict[str, Any]]:
        rows = self._conn.execute(
            """
            SELECT run_id, body_json, superseded_by, simulation_label, created_at
            FROM scorecard_run WHERE care_team_id=? ORDER BY created_at DESC;
            """,
            (care_team_id,),
        ).fetchall()
        out: List[Dict[str, Any]] = []
        for row in rows:
            if not include_superseded and row["superseded_by"]:
                continue
            body = json.loads(row["body_json"])
            body["superseded_by"] = row["superseded_by"]
            body["simulation_label"] = row["simulation_label"]
            body["created_at"] = row["created_at"]
            out.append(body)
        return out


def _episode_from_json(raw: str) -> OperationalEpisode:
    from src.medical.imaging_operational.recorded_bundle import parse_episode_dict

    return parse_episode_dict(json.loads(raw))