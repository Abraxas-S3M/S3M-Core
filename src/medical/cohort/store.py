"""SQLite store for versioned cohort definitions and run audit trail."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.medical.cohort.models import (
    ApprovalStatus,
    CohortDefinitionBody,
    CohortDefinitionRecord,
    CohortRunRecord,
    CohortRunResult,
    CaseClassification,
    ObservationEventRef,
    TimeWindowSpec,
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS medx_cohort_definitions (
    definition_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    tenant_id TEXT NOT NULL,
    study_identity_id TEXT NOT NULL,
    author_actor_id TEXT NOT NULL,
    reviewer_actor_id TEXT,
    approval_status TEXT NOT NULL,
    compatible_data_profile_version TEXT NOT NULL,
    body_json TEXT NOT NULL,
    superseded_by_version INTEGER,
    created_at TEXT NOT NULL,
    contract_version TEXT NOT NULL,
    PRIMARY KEY (definition_id, version)
);

CREATE TABLE IF NOT EXISTS medx_cohort_runs (
    run_id TEXT PRIMARY KEY,
    definition_id TEXT NOT NULL,
    definition_version INTEGER NOT NULL,
    tenant_id TEXT NOT NULL,
    site_id TEXT NOT NULL,
    data_checkpoint_id TEXT NOT NULL,
    trial_mode INTEGER NOT NULL,
    result_json TEXT NOT NULL,
    executed_at TEXT NOT NULL,
    executed_by_actor_id TEXT NOT NULL
);
"""


def _body_from_json(raw: str) -> CohortDefinitionBody:
    data = json.loads(raw)
    return CohortDefinitionBody(
        study_purpose=str(data["study_purpose"]),
        approved_event=ObservationEventRef.from_dict(data["approved_event"]),
        inclusion_rules=tuple(data.get("inclusion_rules") or []),
        exclusion_rules=tuple(data.get("exclusion_rules") or []),
        time_window=TimeWindowSpec.from_dict(data["time_window"]),
        required_data_completeness=tuple(data.get("required_data_completeness") or []),
        outcome_definition=dict(data.get("outcome_definition") or {}),
        permitted_aggregate_measures=tuple(data.get("permitted_aggregate_measures") or []),
        declarative_query=dict(data["declarative_query"]),
    )


class CohortStore:
    def __init__(self, db_path: Path) -> None:
        self._path = db_path
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(SCHEMA_SQL)
        self._conn.commit()

    @property
    def connection(self) -> sqlite3.Connection:
        return self._conn

    def insert_definition(self, record: CohortDefinitionRecord) -> None:
        self._conn.execute(
            """
            INSERT INTO medx_cohort_definitions
            (definition_id, version, tenant_id, study_identity_id, author_actor_id,
             reviewer_actor_id, approval_status, compatible_data_profile_version,
             body_json, superseded_by_version, created_at, contract_version)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                record.definition_id,
                record.version,
                record.tenant_id,
                record.study_identity_id,
                record.author_actor_id,
                record.reviewer_actor_id,
                record.approval_status.value,
                record.compatible_data_profile_version,
                record.body.canonical_json(),
                record.superseded_by_version,
                record.created_at,
                record.contract_version,
            ),
        )
        self._conn.commit()

    def update_definition_status(
        self,
        *,
        definition_id: str,
        version: int,
        approval_status: ApprovalStatus,
        reviewer_actor_id: Optional[str] = None,
        superseded_by_version: Optional[int] = None,
    ) -> None:
        self._conn.execute(
            """
            UPDATE medx_cohort_definitions
            SET approval_status = ?, reviewer_actor_id = COALESCE(?, reviewer_actor_id),
                superseded_by_version = COALESCE(?, superseded_by_version)
            WHERE definition_id = ? AND version = ?;
            """,
            (
                approval_status.value,
                reviewer_actor_id,
                superseded_by_version,
                definition_id,
                version,
            ),
        )
        self._conn.commit()

    def get_definition(self, definition_id: str, version: int) -> Optional[CohortDefinitionRecord]:
        row = self._conn.execute(
            """
            SELECT * FROM medx_cohort_definitions
            WHERE definition_id = ? AND version = ?;
            """,
            (definition_id, version),
        ).fetchone()
        if not row:
            return None
        return self._row_to_definition(row)

    def latest_version(self, definition_id: str) -> int:
        row = self._conn.execute(
            "SELECT MAX(version) AS mv FROM medx_cohort_definitions WHERE definition_id = ?;",
            (definition_id,),
        ).fetchone()
        return int(row["mv"] or 0)

    def list_versions(self, definition_id: str) -> List[CohortDefinitionRecord]:
        rows = self._conn.execute(
            "SELECT * FROM medx_cohort_definitions WHERE definition_id = ? ORDER BY version;",
            (definition_id,),
        ).fetchall()
        return [self._row_to_definition(r) for r in rows]

    def insert_run(self, record: CohortRunRecord) -> None:
        self._conn.execute(
            """
            INSERT INTO medx_cohort_runs
            (run_id, definition_id, definition_version, tenant_id, site_id,
             data_checkpoint_id, trial_mode, result_json, executed_at, executed_by_actor_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                record.run_id,
                record.definition_id,
                record.definition_version,
                record.tenant_id,
                record.site_id,
                record.data_checkpoint_id,
                1 if record.trial_mode else 0,
                json.dumps(record.result.to_dict(), ensure_ascii=True, sort_keys=True),
                record.executed_at,
                record.executed_by_actor_id,
            ),
        )
        self._conn.commit()

    def get_run(self, run_id: str) -> Optional[CohortRunRecord]:
        row = self._conn.execute("SELECT * FROM medx_cohort_runs WHERE run_id = ?;", (run_id,)).fetchone()
        if not row:
            return None
        result_data = json.loads(row["result_json"])
        classifications = tuple(
            CaseClassification(
                synthetic_case_id=str(c["synthetic_case_id"]),
                eligibility=str(c["eligibility"]),
                reasons=tuple(c.get("reasons") or []),
            )
            for c in result_data.get("trial_inspection") or []
        )
        result = CohortRunResult(
            aggregates=result_data.get("aggregates") or {},
            denominator_eligible=int(result_data.get("denominator_eligible") or 0),
            incomplete_follow_up_count=int(result_data.get("incomplete_follow_up_count") or 0),
            suppressed_fields=list(result_data.get("suppressed_fields") or []),
            coverage=dict(result_data.get("coverage") or {}),
            missing_data_summary=dict(result_data.get("missing_data_summary") or {}),
            case_classifications=classifications,
            comparability_warnings=tuple(result_data.get("comparability_warnings") or []),
        )
        return CohortRunRecord(
            run_id=str(row["run_id"]),
            definition_id=str(row["definition_id"]),
            definition_version=int(row["definition_version"]),
            tenant_id=str(row["tenant_id"]),
            site_id=str(row["site_id"]),
            data_checkpoint_id=str(row["data_checkpoint_id"]),
            trial_mode=bool(row["trial_mode"]),
            result=result,
            executed_at=str(row["executed_at"]),
            executed_by_actor_id=str(row["executed_by_actor_id"]),
        )

    def _row_to_definition(self, row: sqlite3.Row) -> CohortDefinitionRecord:
        body = _body_from_json(str(row["body_json"]))
        return CohortDefinitionRecord(
            definition_id=str(row["definition_id"]),
            version=int(row["version"]),
            tenant_id=str(row["tenant_id"]),
            study_identity_id=str(row["study_identity_id"]),
            author_actor_id=str(row["author_actor_id"]),
            reviewer_actor_id=row["reviewer_actor_id"],
            approval_status=ApprovalStatus(str(row["approval_status"])),
            compatible_data_profile_version=str(row["compatible_data_profile_version"]),
            body=body,
            superseded_by_version=row["superseded_by_version"],
            created_at=str(row["created_at"]),
            contract_version=str(row["contract_version"]),
        )


def new_definition_id() -> str:
    return f"cohort-def-{uuid.uuid4().hex[:16]}"


def new_run_id() -> str:
    return f"cohort-run-{uuid.uuid4().hex[:16]}"