"""Research workspace repository — grants, aggregates, and versioned study runs."""

from __future__ import annotations

import json
import sqlite3
from typing import Any, Dict, List, Optional

from src.medical.research.authz import ResearchPurposeGrant
from src.medical.research.cohort import CohortApprovalRecord
from src.medical.research.db import get_research_connection, migrate_research_schema
from src.medical.research.federated import FederatedAggregateCell
from src.medical.research.models import (
    AggregateInputRef,
    DataCheckpointRef,
    MetricEvidence,
    SiteParticipation,
    SoftwareEnvironment,
    StudyPurpose,
    StudyRunManifest,
    StudyRunRecord,
    StudyRunState,
)


class ResearchRepository:
    def __init__(self, conn: Optional[sqlite3.Connection] = None) -> None:
        self._conn = conn or get_research_connection()
        migrate_research_schema(self._conn)

    @property
    def connection(self) -> sqlite3.Connection:
        return self._conn

    def upsert_grant(self, grant: ResearchPurposeGrant) -> None:
        self._conn.execute(
            """
            INSERT INTO medx_research_purpose_grant (
                approval_id, tenant_id, study_purpose, cohort_approval_id,
                approved_cohort_version, policy_version, expires_at, approved_by, export_allowed
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(approval_id) DO UPDATE SET
                expires_at=excluded.expires_at,
                policy_version=excluded.policy_version,
                export_allowed=excluded.export_allowed;
            """,
            (
                grant.approval_id,
                grant.tenant_id,
                grant.study_purpose.value,
                grant.cohort_approval_id,
                grant.approved_cohort_version,
                grant.policy_version,
                grant.expires_at,
                grant.approved_by,
                1 if grant.export_allowed else 0,
            ),
        )
        self._conn.commit()

    def get_grant(self, approval_id: str) -> Optional[ResearchPurposeGrant]:
        row = self._conn.execute(
            "SELECT * FROM medx_research_purpose_grant WHERE approval_id=?;",
            (approval_id,),
        ).fetchone()
        if not row:
            return None
        return ResearchPurposeGrant(
            approval_id=str(row["approval_id"]),
            tenant_id=str(row["tenant_id"]),
            study_purpose=StudyPurpose(str(row["study_purpose"])),
            cohort_approval_id=str(row["cohort_approval_id"]),
            approved_cohort_version=str(row["approved_cohort_version"]),
            policy_version=str(row["policy_version"]),
            expires_at=str(row["expires_at"]),
            approved_by=str(row["approved_by"]),
            export_allowed=bool(row["export_allowed"]),
        )

    def upsert_cohort(self, record: CohortApprovalRecord) -> None:
        self._conn.execute(
            """
            INSERT INTO medx_cohort_approval (
                cohort_approval_id, version, tenant_id, label, criteria_json, digest
            ) VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(cohort_approval_id, version) DO UPDATE SET digest=excluded.digest;
            """,
            (
                record.cohort_approval_id,
                record.version,
                record.tenant_id,
                record.label,
                json.dumps(record.criteria, sort_keys=True),
                record.digest,
            ),
        )
        self._conn.commit()

    def get_cohort(self, cohort_approval_id: str, version: str) -> Optional[CohortApprovalRecord]:
        row = self._conn.execute(
            """
            SELECT * FROM medx_cohort_approval
            WHERE cohort_approval_id=? AND version=?;
            """,
            (cohort_approval_id, version),
        ).fetchone()
        if not row:
            return None
        return CohortApprovalRecord(
            cohort_approval_id=str(row["cohort_approval_id"]),
            version=str(row["version"]),
            tenant_id=str(row["tenant_id"]),
            label=str(row["label"]),
            criteria=json.loads(row["criteria_json"]),
            digest=str(row["digest"]),
        )

    def upsert_aggregate(self, cell: FederatedAggregateCell) -> None:
        self._conn.execute(
            """
            INSERT INTO medx_federated_aggregate (
                aggregate_id, version, site_id, tenant_id, checkpoint_id,
                digest, counts_json, superseded_by_version
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(aggregate_id, version, site_id) DO UPDATE SET
                digest=excluded.digest,
                counts_json=excluded.counts_json,
                superseded_by_version=excluded.superseded_by_version;
            """,
            (
                cell.aggregate_id,
                cell.version,
                cell.site_id,
                cell.tenant_id,
                cell.checkpoint_id,
                cell.digest,
                json.dumps(cell.counts, sort_keys=True),
                cell.superseded_by_version,
            ),
        )
        self._conn.commit()

    def list_aggregates(
        self, *, tenant_id: str, aggregate_id: str
    ) -> List[FederatedAggregateCell]:
        rows = self._conn.execute(
            """
            SELECT * FROM medx_federated_aggregate
            WHERE tenant_id=? AND aggregate_id=?;
            """,
            (tenant_id, aggregate_id),
        ).fetchall()
        out: List[FederatedAggregateCell] = []
        for row in rows:
            out.append(
                FederatedAggregateCell(
                    aggregate_id=str(row["aggregate_id"]),
                    version=str(row["version"]),
                    site_id=str(row["site_id"]),
                    tenant_id=str(row["tenant_id"]),
                    checkpoint_id=str(row["checkpoint_id"]),
                    digest=str(row["digest"]),
                    counts=json.loads(row["counts_json"]),
                    superseded_by_version=row["superseded_by_version"],
                )
            )
        return out

    def get_aggregate(
        self, *, tenant_id: str, aggregate_id: str, version: str, site_id: str
    ) -> Optional[FederatedAggregateCell]:
        row = self._conn.execute(
            """
            SELECT * FROM medx_federated_aggregate
            WHERE tenant_id=? AND aggregate_id=? AND version=? AND site_id=?;
            """,
            (tenant_id, aggregate_id, version, site_id),
        ).fetchone()
        if not row:
            return None
        return FederatedAggregateCell(
            aggregate_id=str(row["aggregate_id"]),
            version=str(row["version"]),
            site_id=str(row["site_id"]),
            tenant_id=str(row["tenant_id"]),
            checkpoint_id=str(row["checkpoint_id"]),
            digest=str(row["digest"]),
            counts=json.loads(row["counts_json"]),
            superseded_by_version=row["superseded_by_version"],
        )

    def save_run(self, record: StudyRunRecord) -> None:
        self._conn.execute(
            """
            INSERT INTO medx_research_study_run (
                run_id, tenant_id, state, study_purpose, manifest_json,
                numerical_output_json, metrics_json, validation_errors_json,
                shape_valid, interrupted, prior_run_id, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(run_id) DO UPDATE SET
                state=excluded.state,
                manifest_json=excluded.manifest_json,
                numerical_output_json=excluded.numerical_output_json,
                metrics_json=excluded.metrics_json,
                validation_errors_json=excluded.validation_errors_json,
                shape_valid=excluded.shape_valid,
                interrupted=excluded.interrupted,
                prior_run_id=excluded.prior_run_id,
                updated_at=excluded.updated_at;
            """,
            (
                record.run_id,
                record.tenant_id,
                record.state.value,
                record.manifest.study_purpose.value,
                json.dumps(record.manifest.to_dict(), sort_keys=True),
                json.dumps(record.numerical_output, sort_keys=True),
                json.dumps([m.to_dict() for m in record.metrics], sort_keys=True),
                json.dumps(record.validation_errors, sort_keys=True),
                1 if record.shape_valid else 0,
                1 if record.interrupted else 0,
                record.manifest.prior_run_id,
                record.created_at,
                record.updated_at,
            ),
        )
        self._conn.commit()

    def get_run(self, run_id: str) -> Optional[StudyRunRecord]:
        row = self._conn.execute(
            "SELECT * FROM medx_research_study_run WHERE run_id=?;",
            (run_id,),
        ).fetchone()
        if not row:
            return None
        return self._row_to_run(row)

    def _row_to_run(self, row: sqlite3.Row) -> StudyRunRecord:
        manifest_data = json.loads(row["manifest_json"])
        metrics_raw = json.loads(row["metrics_json"])
        metrics = [
            MetricEvidence(
                metric_id=m["metric_id"],
                headline_value=m.get("headline_value"),
                denominator=int(m["denominator"]),
                numerator=int(m["numerator"]),
                completion_state=str(m["completion_state"]),
                missing_data_limitation=m.get("missing_data_limitation"),
                policy_suppressed=bool(m.get("policy_suppressed")),
                suppression_reason=m.get("suppression_reason"),
                evidence_notes=str(m.get("evidence_notes") or ""),
            )
            for m in metrics_raw
        ]
        manifest = StudyRunManifest(
            manifest_schema_version=str(manifest_data["manifest_schema_version"]),
            run_id=str(manifest_data["run_id"]),
            study_purpose=StudyPurpose(str(manifest_data["study_purpose"])),
            study_approval_id=str(manifest_data["study_approval_id"]),
            approved_cohort_version=str(manifest_data["approved_cohort_version"]),
            cohort_approval_id=str(manifest_data["cohort_approval_id"]),
            input_aggregates=[
                AggregateInputRef(**a) for a in manifest_data.get("input_aggregates") or []
            ],
            site_participation=[
                SiteParticipation(**s) for s in manifest_data.get("site_participation") or []
            ],
            data_checkpoints=[
                DataCheckpointRef(**c) for c in manifest_data.get("data_checkpoints") or []
            ],
            analysis_code_version=str(manifest_data["analysis_code_version"]),
            metric_definitions_version=str(manifest_data["metric_definitions_version"]),
            policy_version=str(manifest_data["policy_version"]),
            parameters=dict(manifest_data.get("parameters") or {}),
            software_environment=SoftwareEnvironment(**manifest_data["software_environment"]),
            initiated_by=str(manifest_data["initiated_by"]),
            reviewed_by=manifest_data.get("reviewed_by"),
            prior_run_id=manifest_data.get("prior_run_id"),
            input_change_summary=manifest_data.get("input_change_summary"),
            resume_token=manifest_data.get("resume_token"),
        )
        return StudyRunRecord(
            run_id=str(row["run_id"]),
            tenant_id=str(row["tenant_id"]),
            state=StudyRunState(str(row["state"])),
            manifest=manifest,
            numerical_output=json.loads(row["numerical_output_json"]),
            metrics=metrics,
            validation_errors=json.loads(row["validation_errors_json"]),
            shape_valid=bool(row["shape_valid"]),
            interrupted=bool(row["interrupted"]),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
        )