"""MEDX forecast service — issuance, outcomes, grants-aware reads, cohort metrics."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any, Dict, List, Optional, Set

from src.medical.forecast.baseline import compute_personal_baseline
from src.medical.forecast.constants import (
    DEFAULT_PRODUCER_ID,
    FIXED_HORIZON_DAYS,
    HBA1C_LOINC,
    REFERENCE_BAND_UPPER,
    SYNTHETIC_COHORT_ID,
    SYNTHETIC_FORECAST_TARGET,
    SYNTHETIC_OUTCOME_DEFINITION_ID,
)
from src.medical.forecast.evaluation import cohort_synthetic_evaluation
from src.medical.forecast.models import (
    ForecastRecord,
    ForecastRevisionCause,
    InputCoverage,
    OutcomeLinkageState,
)
from src.medical.forecast.policy import ForecastPolicy, default_producer_version, load_forecast_policy
from src.medical.forecast.predictor import synthetic_deterministic_predict
from src.medical.forecast.repository import ForecastLedgerRepository
from src.medical.pet.canonical import semantic_digest
from src.medical.pet.principal import MedxPrincipal
from src.medical.pet.service import PatientEvidenceService, get_patient_evidence_service
from src.medical.pet.store import PatientEvidenceStore


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _evidence_rows_with_payload(store: PatientEvidenceStore, rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for row in rows:
        if "payload" in row:
            payload = row["payload"]
        else:
            payload = json.loads(str(row.get("payload_json") or "{}"))
        out.append(
            {
                "revision_id": row.get("revision_id"),
                "binding_id": row.get("binding_id"),
                "commit_seq": row.get("commit_seq"),
                "payload": payload,
                "chain_unresolved": bool(row.get("chain_unresolved")),
            }
        )
    return out


def _coverage_from_evidence(evidence: List[Dict[str, Any]]) -> InputCoverage:
    obs = 0
    bindings: Set[int] = set()
    for row in evidence:
        payload = row.get("payload") or {}
        if str(payload.get("loinc") or "") == HBA1C_LOINC:
            obs += 1
            bindings.add(int(row.get("binding_id") or 0))
    missing = [] if obs else ["hba1c_observation"]
    return InputCoverage(observation_count=obs, binding_ids=sorted(bindings), missing_families=missing)


class MedxForecastService:
    def __init__(
        self,
        evidence_service: PatientEvidenceService,
        *,
        policy: Optional[ForecastPolicy] = None,
    ) -> None:
        self._evidence = evidence_service
        self._store = evidence_service._store
        self._repo = ForecastLedgerRepository(self._store)
        self._policy = policy or load_forecast_policy()

    def issue_forecast(
        self,
        principal: MedxPrincipal,
        *,
        patient_id: str,
        evidence_checkpoint_commit_seq: int,
        producer_id: str = DEFAULT_PRODUCER_ID,
        producer_version: Optional[str] = None,
        policy_version: Optional[str] = None,
        horizon_days: int = FIXED_HORIZON_DAYS,
        forecast_target: str = SYNTHETIC_FORECAST_TARGET,
        synthetic_cohort_id: str = SYNTHETIC_COHORT_ID,
        revision_cause: Optional[ForecastRevisionCause] = None,
        force_reissue: bool = False,
    ) -> Dict[str, Any]:
        principal.require_patient(patient_id)
        pv = producer_version or default_producer_version()
        pol_ver = policy_version or self._policy.policy_version
        if pol_ver != self._policy.policy_version:
            alt = load_forecast_policy()
            if pol_ver == alt.policy_version:
                self._policy = alt

        evidence_raw = self._store.current_evidence_for_patient(
            tenant_id=principal.tenant_id,
            patient_id=patient_id,
            as_of_commit=evidence_checkpoint_commit_seq,
        )
        evidence = _evidence_rows_with_payload(self._store, evidence_raw)
        coverage = _coverage_from_evidence(evidence)
        chain_unresolved = any(bool(r.get("chain_unresolved")) for r in evidence_raw)

        abstention = self._policy.validate_issuance(
            forecast_target=forecast_target,
            horizon_days=horizon_days,
            producer_id=producer_id,
            coverage=coverage,
            chain_unresolved=chain_unresolved,
        )

        prior_cp = self._repo.latest_prior_checkpoint(
            tenant_id=principal.tenant_id,
            patient_id=patient_id,
            forecast_target=forecast_target,
        )
        if revision_cause is None:
            if prior_cp is None:
                revision_cause = ForecastRevisionCause.INITIAL
            elif prior_cp != evidence_checkpoint_commit_seq:
                revision_cause = ForecastRevisionCause.NEW_EVIDENCE
            else:
                revision_cause = ForecastRevisionCause.PRODUCER_VERSION

        if not force_reissue and prior_cp == evidence_checkpoint_commit_seq:
            existing = self._repo.list_forecasts(
                tenant_id=principal.tenant_id, patient_id=patient_id, forecast_target=forecast_target
            )
            for row in reversed(existing):
                if (
                    int(row["evidence_checkpoint_commit_seq"]) == evidence_checkpoint_commit_seq
                    and row["producer_version"] == pv
                    and row["policy_version"] == pol_ver
                    and int(row["horizon_days"]) == horizon_days
                ):
                    return {"duplicate": True, "forecast": row}

        baseline = compute_personal_baseline(
            self._store,
            tenant_id=principal.tenant_id,
            patient_id=patient_id,
            evidence_checkpoint_commit_seq=evidence_checkpoint_commit_seq,
            policy_version=pol_ver,
        )
        pred = synthetic_deterministic_predict(evidence=evidence, baseline=baseline, coverage=coverage)
        if abstention:
            score = None
            abstain_reason = abstention
        elif pred.abstention_reason:
            score = None
            abstain_reason = pred.abstention_reason
        else:
            score = pred.score
            abstain_reason = None

        digest_material = {
            "commit_seq": evidence_checkpoint_commit_seq,
            "revisions": sorted(str(r.get("revision_id")) for r in evidence_raw),
        }
        snap_id = self._repo.insert_authorized_snapshot(
            tenant_id=principal.tenant_id,
            patient_id=patient_id,
            evidence_checkpoint_commit_seq=evidence_checkpoint_commit_seq,
            evidence_digest=semantic_digest(digest_material),
        )
        record = ForecastRecord(
            forecast_id=f"fc-{uuid.uuid4().hex[:24]}",
            tenant_id=principal.tenant_id,
            patient_id=patient_id,
            forecast_target=forecast_target,
            horizon_days=horizon_days,
            issued_at=_utc_now(),
            evidence_snapshot_id=snap_id,
            evidence_checkpoint_commit_seq=evidence_checkpoint_commit_seq,
            producer_id=producer_id,
            producer_version=pv,
            policy_version=pol_ver,
            input_coverage=coverage,
            score=score,
            abstention_reason=abstain_reason,
            synthetic_cohort_id=synthetic_cohort_id,
            revision_cause=revision_cause,
            prior_evidence_checkpoint_commit_seq=prior_cp,
        )
        self._repo.append_forecast(record)
        self._store.connection.commit()
        return {
            "forecast": record.to_dict(),
            "baseline": baseline,
            "predictor_trace": pred.feature_trace,
            "authorized_snapshot_id": snap_id,
        }

    def link_outcome(
        self,
        principal: MedxPrincipal,
        *,
        forecast_id: str,
        linkage_state: OutcomeLinkageState,
        source_event_revision_id: Optional[str] = None,
        observed_hba1c: Optional[float] = None,
        corrects_outcome_record_id: Optional[str] = None,
        as_of_simulated_now: Optional[str] = None,
    ) -> Dict[str, Any]:
        row = self._repo.get_forecast(tenant_id=principal.tenant_id, forecast_id=forecast_id)
        principal.require_patient(str(row["patient_id"]))
        observed_value = None
        if observed_hba1c is not None:
            observed_value = {
                "loinc": HBA1C_LOINC,
                "value": observed_hba1c,
                "binary_outcome": 1 if observed_hba1c > REFERENCE_BAND_UPPER else 0,
            }
        oid = self._repo.append_outcome(
            forecast_id=forecast_id,
            linkage_state=linkage_state,
            outcome_definition_id=SYNTHETIC_OUTCOME_DEFINITION_ID,
            source_event_revision_id=source_event_revision_id,
            observed_value=observed_value,
            corrects_outcome_record_id=corrects_outcome_record_id,
        )
        eval_payload: Optional[Dict[str, Any]] = None
        if linkage_state == OutcomeLinkageState.OBSERVED and observed_value is not None and row.get("score") is not None:
            p = float(row["score"])
            y = float(observed_value["binary_outcome"])
            brier = (p - y) ** 2
            eval_payload = {
                "evaluation_id": self._repo.append_outcome_evaluation(
                    outcome_record_id=oid,
                    brier_contribution=brier,
                    metric={"brier": brier, "p": p, "y": y},
                ),
                "brier_contribution": brier,
            }
        self._store.connection.commit()
        return {
            "outcome_record_id": oid,
            "linkage_state": linkage_state.value,
            "evaluation": eval_payload,
            "simulated_now": as_of_simulated_now,
        }

    def list_forecast_history(
        self,
        principal: MedxPrincipal,
        *,
        patient_id: str,
        granted_binding_ids: Optional[Set[int]] = None,
    ) -> Dict[str, Any]:
        principal.require_patient(patient_id)
        forecasts = self._repo.list_forecasts(
            tenant_id=principal.tenant_id, patient_id=patient_id, forecast_target=SYNTHETIC_FORECAST_TARGET
        )
        for fc in forecasts:
            fc["outcomes"] = self._repo.list_outcomes(forecast_id=str(fc["forecast_id"]))
            for oc in fc["outcomes"]:
                oc["evaluations"] = self._repo.list_evaluations(outcome_record_id=str(oc["outcome_record_id"]))
            if granted_binding_ids is not None:
                cov = fc.get("input_coverage") or {}
                bids = set(int(x) for x in cov.get("binding_ids") or [])
                if not bids.issubset(granted_binding_ids):
                    fc["input_coverage"] = {"redacted": True, "reason": "grant_revoked"}
                    fc["score"] = None
        return {"patient_id": patient_id, "forecasts": forecasts, "synthetic_only": True}

    def cohort_evaluation(
        self, principal: MedxPrincipal, *, synthetic_cohort_id: str = SYNTHETIC_COHORT_ID
    ) -> Dict[str, Any]:
        rows = self._repo.conn.execute(
            """
            SELECT f.*, o.outcome_record_id, o.linkage_state, o.observed_value_json, e.brier_contribution
            FROM medx_forecast_ledger f
            LEFT JOIN medx_forecast_outcomes o ON o.forecast_id = f.forecast_id
            LEFT JOIN medx_forecast_outcome_evaluations e ON e.outcome_record_id = o.outcome_record_id
            WHERE f.tenant_id=? AND f.synthetic_cohort_id=?
            ORDER BY f.issued_at;
            """,
            (principal.tenant_id, synthetic_cohort_id),
        ).fetchall()
        return cohort_synthetic_evaluation(rows)

    def clinician_demo_comparison(
        self,
        principal: MedxPrincipal,
        *,
        patient_id: str,
        forecast_ids: List[str],
        granted_binding_ids: Optional[Set[int]] = None,
    ) -> Dict[str, Any]:
        principal.require_patient(patient_id)
        if len(forecast_ids) != 2:
            raise ValueError("demo comparison requires exactly two forecast_ids")
        details = []
        for fid in forecast_ids:
            fc = self._repo.get_forecast(tenant_id=principal.tenant_id, forecast_id=fid)
            fc["outcomes"] = self._repo.list_outcomes(forecast_id=fid)
            evidence = self._store.current_evidence_for_patient(
                tenant_id=principal.tenant_id,
                patient_id=patient_id,
                as_of_commit=int(fc["evidence_checkpoint_commit_seq"]),
            )
            inputs = _evidence_rows_with_payload(self._store, evidence)
            if granted_binding_ids is not None:
                inputs = [r for r in inputs if int(r.get("binding_id") or 0) in granted_binding_ids]
            details.append(
                {
                    "forecast": fc,
                    "inputs_at_checkpoint": inputs,
                    "outcome_known": any(
                        o.get("linkage_state") == OutcomeLinkageState.OBSERVED.value for o in fc["outcomes"]
                    ),
                }
            )
        a, b = details[0], details[1]
        return {
            "synthetic_label": "MEDX_FORECAST_DEMO_COMPARISON",
            "patient_id": patient_id,
            "what_changed": {
                "score": {"earlier": a["forecast"].get("score"), "later": b["forecast"].get("score")},
                "revision_cause": b["forecast"].get("revision_cause"),
                "evidence_checkpoint": {
                    "earlier": a["forecast"].get("evidence_checkpoint_commit_seq"),
                    "later": b["forecast"].get("evidence_checkpoint_commit_seq"),
                },
                "producer_version": {
                    "earlier": a["forecast"].get("producer_version"),
                    "later": b["forecast"].get("producer_version"),
                },
                "medx_learned_at_commit": b["forecast"].get("evidence_checkpoint_commit_seq"),
            },
            "forecasts": details,
            "no_clinical_actions": True,
        }


@lru_cache(maxsize=1)
def get_medx_forecast_service() -> MedxForecastService:
    return MedxForecastService(get_patient_evidence_service())