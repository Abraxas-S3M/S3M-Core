"""Two-site research aggregate store with suppression metadata (Prompt 24)."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.medical.pilot.constants import RESEARCH_ALPHA, RESEARCH_BETA


def research_db_path() -> str:
    raw = (os.environ.get("S3M_MEDX_RESEARCH_DB") or "").strip()
    if raw:
        return raw
    return str(Path("data/medx_pilot_rehearsal/local/research_sites.db"))


class ResearchSiteStore:
    def __init__(self, path: Optional[str] = None) -> None:
        self._path = path or research_db_path()
        Path(self._path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self._path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS site_aggregates (
                site_id TEXT NOT NULL,
                cohort_id TEXT NOT NULL,
                aggregate_version INTEGER NOT NULL,
                approved_at TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                reproducibility_digest TEXT NOT NULL,
                PRIMARY KEY (site_id, cohort_id, aggregate_version)
            );
            CREATE TABLE IF NOT EXISTS reviewed_results (
                result_id TEXT PRIMARY KEY,
                site_id TEXT NOT NULL,
                cohort_id TEXT NOT NULL,
                digest TEXT NOT NULL,
                payload_json TEXT NOT NULL
            );
            """
        )

    def reset_all(self) -> None:
        self._conn.executescript("DELETE FROM reviewed_results; DELETE FROM site_aggregates;")
        self._conn.commit()

    def register_aggregate(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        site_id = str(payload["site_id"])
        cohort_id = str(payload["cohort_id"])
        version = int(payload.get("aggregate_version") or 1)
        body = {k: v for k, v in payload.items() if k != "reproducibility_digest"}
        canonical = json.dumps(body, sort_keys=True, separators=(",", ":"))
        digest = f"sha256:{hashlib.sha256(canonical.encode()).hexdigest()}"
        payload = dict(payload)
        payload["reproducibility_digest"] = digest
        self._conn.execute(
            """
            INSERT OR REPLACE INTO site_aggregates (
                site_id, cohort_id, aggregate_version, approved_at, payload_json, reproducibility_digest
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                site_id,
                cohort_id,
                version,
                str(payload.get("approved_at") or ""),
                json.dumps(payload, sort_keys=True),
                digest,
            ),
        )
        self._conn.commit()
        return payload

    def compare_sites(self, *, cohort_id: str, site_a: str, site_b: str) -> Dict[str, Any]:
        def _load(site: str) -> Dict[str, Any]:
            row = self._conn.execute(
                """
                SELECT payload_json FROM site_aggregates
                WHERE site_id = ? AND cohort_id = ?
                ORDER BY aggregate_version DESC LIMIT 1
                """,
                (site, cohort_id),
            ).fetchone()
            if row is None:
                raise KeyError(f"missing aggregate for {site}")
            return json.loads(str(row["payload_json"]))

        a = _load(site_a)
        b = _load(site_b)
        ma, mb = a.get("metrics") or {}, b.get("metrics") or {}
        return {
            "cohort_id": cohort_id,
            "site_a": site_a,
            "site_b": site_b,
            "coverage": {
                site_a: {
                    "included": ma.get("included_subjects"),
                    "eligible": ma.get("eligible_subjects"),
                    "suppressed": ma.get("suppressed_subjects"),
                    "suppression_reasons": ma.get("suppression_reasons"),
                },
                site_b: {
                    "included": mb.get("included_subjects"),
                    "eligible": mb.get("eligible_subjects"),
                    "suppressed": mb.get("suppressed_subjects"),
                    "suppression_reasons": mb.get("suppression_reasons"),
                },
            },
            "mean_nodule_delta_mm": round(float(mb.get("mean_nodule_mm", 0)) - float(ma.get("mean_nodule_mm", 0)), 3),
        }

    def reproduce_reviewed_result(self, *, site_id: str, cohort_id: str) -> Dict[str, Any]:
        row = self._conn.execute(
            """
            SELECT payload_json, reproducibility_digest FROM site_aggregates
            WHERE site_id = ? AND cohort_id = ?
            ORDER BY aggregate_version DESC LIMIT 1
            """,
            (site_id, cohort_id),
        ).fetchone()
        if row is None:
            raise KeyError("aggregate missing")
        payload = json.loads(str(row["payload_json"]))
        body = {k: v for k, v in payload.items() if k != "reproducibility_digest"}
        canonical = json.dumps(body, sort_keys=True, separators=(",", ":"))
        digest = hashlib.sha256(canonical.encode()).hexdigest()
        stored = str(row["reproducibility_digest"])
        result_id = f"research-result-{site_id}-{cohort_id}"
        recomputed = f"sha256:{digest}"
        out = {
            "result_id": result_id,
            "site_id": site_id,
            "cohort_id": cohort_id,
            "recomputed_digest": recomputed,
            "fixture_digest": stored,
            "matches_fixture": recomputed == stored,
            "metrics": payload.get("metrics"),
        }
        self._conn.execute(
            """
            INSERT OR REPLACE INTO reviewed_results (result_id, site_id, cohort_id, digest, payload_json)
            VALUES (?, ?, ?, ?, ?)
            """,
            (result_id, site_id, cohort_id, out["recomputed_digest"], canonical),
        )
        self._conn.commit()
        return out

    def site_isolated_view(self, *, site_id: str, cohort_id: str) -> Dict[str, Any]:
        """Return only this site's aggregate — simulates cross-site access isolation."""
        row = self._conn.execute(
            """
            SELECT site_id, cohort_id, aggregate_version, approved_at, payload_json
            FROM site_aggregates WHERE site_id = ? AND cohort_id = ?
            ORDER BY aggregate_version DESC LIMIT 1
            """,
            (site_id, cohort_id),
        ).fetchone()
        if row is None:
            return {"site_id": site_id, "cohort_id": cohort_id, "found": False}
        payload = json.loads(str(row["payload_json"]))
        return {
            "site_id": site_id,
            "cohort_id": cohort_id,
            "found": True,
            "aggregate": payload,
            "other_sites_redacted": True,
        }


@lru_cache(maxsize=1)
def get_research_store() -> ResearchSiteStore:
    return ResearchSiteStore()


def clear_research_store_cache() -> None:
    get_research_store.cache_clear()  # type: ignore[attr-defined]


def load_research_fixtures() -> List[Dict[str, Any]]:
    return [
        json.loads(RESEARCH_ALPHA.read_text(encoding="utf-8")),
        json.loads(RESEARCH_BETA.read_text(encoding="utf-8")),
    ]