"""SQLite persistence helpers for the MEDX forecast ledger on the patient profile store."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from src.medical.forecast.models import ForecastRecord, ForecastRevisionCause, InputCoverage, OutcomeLinkageState
from src.medical.pet.store import PatientEvidenceStore


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ForecastLedgerRepository:
    def __init__(self, store: PatientEvidenceStore) -> None:
        self._store = store

    @property
    def conn(self):
        return self._store.connection

    def insert_authorized_snapshot(
        self,
        *,
        tenant_id: str,
        patient_id: str,
        evidence_checkpoint_commit_seq: int,
        evidence_digest: str,
    ) -> str:
        snapshot_id = f"snap-{uuid.uuid4().hex[:24]}"
        self.conn.execute(
            """
            INSERT INTO authorized_evidence_snapshots
            (snapshot_id, tenant_id, patient_id, evidence_checkpoint_commit_seq,
             evidence_digest, created_at)
            VALUES (?, ?, ?, ?, ?, ?);
            """,
            (
                snapshot_id,
                tenant_id,
                patient_id,
                evidence_checkpoint_commit_seq,
                evidence_digest,
                _utc_now(),
            ),
        )
        return snapshot_id

    def append_forecast(self, record: ForecastRecord) -> None:
        self.conn.execute(
            """
            INSERT INTO medx_forecast_ledger
            (forecast_id, tenant_id, patient_id, forecast_target, horizon_days, issued_at,
             evidence_snapshot_id, evidence_checkpoint_commit_seq, producer_id, producer_version,
             policy_version, input_coverage_json, score, abstention_reason, synthetic_cohort_id,
             revision_cause, prior_evidence_checkpoint_commit_seq)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                record.forecast_id,
                record.tenant_id,
                record.patient_id,
                record.forecast_target,
                record.horizon_days,
                record.issued_at,
                record.evidence_snapshot_id,
                record.evidence_checkpoint_commit_seq,
                record.producer_id,
                record.producer_version,
                record.policy_version,
                json.dumps(record.input_coverage.to_dict(), ensure_ascii=True, sort_keys=True),
                record.score,
                record.abstention_reason,
                record.synthetic_cohort_id,
                record.revision_cause.value,
                record.prior_evidence_checkpoint_commit_seq,
            ),
        )

    def list_forecasts(
        self, *, tenant_id: str, patient_id: str, forecast_target: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        if forecast_target:
            rows = self.conn.execute(
                """
                SELECT * FROM medx_forecast_ledger
                WHERE tenant_id=? AND patient_id=? AND forecast_target=?
                ORDER BY issued_at ASC, forecast_id ASC;
                """,
                (tenant_id, patient_id, forecast_target),
            ).fetchall()
        else:
            rows = self.conn.execute(
                """
                SELECT * FROM medx_forecast_ledger
                WHERE tenant_id=? AND patient_id=?
                ORDER BY issued_at ASC, forecast_id ASC;
                """,
                (tenant_id, patient_id),
            ).fetchall()
        return [self._forecast_row(r) for r in rows]

    def get_forecast(self, *, tenant_id: str, forecast_id: str) -> Dict[str, Any]:
        row = self.conn.execute(
            "SELECT * FROM medx_forecast_ledger WHERE tenant_id=? AND forecast_id=?;",
            (tenant_id, forecast_id),
        ).fetchone()
        if not row:
            raise KeyError(forecast_id)
        return self._forecast_row(row)

    def append_outcome(
        self,
        *,
        forecast_id: str,
        linkage_state: OutcomeLinkageState,
        outcome_definition_id: str,
        source_event_revision_id: Optional[str],
        observed_value: Optional[Dict[str, Any]],
        corrects_outcome_record_id: Optional[str] = None,
    ) -> str:
        outcome_record_id = f"out-{uuid.uuid4().hex[:24]}"
        self.conn.execute(
            """
            INSERT INTO medx_forecast_outcomes
            (outcome_record_id, forecast_id, linkage_state, outcome_definition_id,
             source_event_revision_id, observed_value_json, evaluated_at, corrects_outcome_record_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                outcome_record_id,
                forecast_id,
                linkage_state.value,
                outcome_definition_id,
                source_event_revision_id,
                json.dumps(observed_value, ensure_ascii=True, sort_keys=True) if observed_value else None,
                _utc_now(),
                corrects_outcome_record_id,
            ),
        )
        return outcome_record_id

    def list_outcomes(self, *, forecast_id: str) -> List[Dict[str, Any]]:
        rows = self.conn.execute(
            """
            SELECT * FROM medx_forecast_outcomes
            WHERE forecast_id=?
            ORDER BY evaluated_at ASC, outcome_record_id ASC;
            """,
            (forecast_id,),
        ).fetchall()
        return [self._outcome_row(r) for r in rows]

    def append_outcome_evaluation(
        self,
        *,
        outcome_record_id: str,
        brier_contribution: Optional[float],
        metric: Dict[str, Any],
    ) -> str:
        evaluation_id = f"eval-{uuid.uuid4().hex[:24]}"
        self.conn.execute(
            """
            INSERT INTO medx_forecast_outcome_evaluations
            (evaluation_id, outcome_record_id, brier_contribution, metric_json, recorded_at)
            VALUES (?, ?, ?, ?, ?);
            """,
            (
                evaluation_id,
                outcome_record_id,
                brier_contribution,
                json.dumps(metric, ensure_ascii=True, sort_keys=True),
                _utc_now(),
            ),
        )
        return evaluation_id

    def list_evaluations(self, *, outcome_record_id: str) -> List[Dict[str, Any]]:
        rows = self.conn.execute(
            """
            SELECT * FROM medx_forecast_outcome_evaluations
            WHERE outcome_record_id=?
            ORDER BY recorded_at ASC;
            """,
            (outcome_record_id,),
        ).fetchall()
        return [
            {
                "evaluation_id": str(r["evaluation_id"]),
                "outcome_record_id": str(r["outcome_record_id"]),
                "brier_contribution": r["brier_contribution"],
                "metric": json.loads(str(r["metric_json"])),
                "recorded_at": str(r["recorded_at"]),
            }
            for r in rows
        ]

    def latest_prior_checkpoint(
        self, *, tenant_id: str, patient_id: str, forecast_target: str
    ) -> Optional[int]:
        row = self.conn.execute(
            """
            SELECT evidence_checkpoint_commit_seq FROM medx_forecast_ledger
            WHERE tenant_id=? AND patient_id=? AND forecast_target=?
            ORDER BY issued_at DESC LIMIT 1;
            """,
            (tenant_id, patient_id, forecast_target),
        ).fetchone()
        return int(row["evidence_checkpoint_commit_seq"]) if row else None

    @staticmethod
    def _forecast_row(row: Any) -> Dict[str, Any]:
        coverage = json.loads(str(row["input_coverage_json"]))
        return {
            "forecast_id": str(row["forecast_id"]),
            "tenant_id": str(row["tenant_id"]),
            "patient_id": str(row["patient_id"]),
            "forecast_target": str(row["forecast_target"]),
            "horizon_days": int(row["horizon_days"]),
            "issued_at": str(row["issued_at"]),
            "evidence_snapshot_id": str(row["evidence_snapshot_id"]),
            "evidence_checkpoint_commit_seq": int(row["evidence_checkpoint_commit_seq"]),
            "producer_id": str(row["producer_id"]),
            "producer_version": str(row["producer_version"]),
            "policy_version": str(row["policy_version"]),
            "input_coverage": coverage,
            "score": row["score"],
            "abstention_reason": row["abstention_reason"],
            "synthetic_cohort_id": str(row["synthetic_cohort_id"]),
            "revision_cause": str(row["revision_cause"]),
            "prior_evidence_checkpoint_commit_seq": row["prior_evidence_checkpoint_commit_seq"],
            "synthetic_simulated_outcome": True,
        }

    @staticmethod
    def _outcome_row(row: Any) -> Dict[str, Any]:
        obs = row["observed_value_json"]
        return {
            "outcome_record_id": str(row["outcome_record_id"]),
            "forecast_id": str(row["forecast_id"]),
            "linkage_state": str(row["linkage_state"]),
            "outcome_definition_id": str(row["outcome_definition_id"]),
            "source_event_revision_id": row["source_event_revision_id"],
            "observed_value": json.loads(obs) if obs else None,
            "evaluated_at": str(row["evaluated_at"]),
            "corrects_outcome_record_id": row["corrects_outcome_record_id"],
        }