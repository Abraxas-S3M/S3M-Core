"""
Cross-feature MEDX verification checkpoint for demo06.

Binds FHIR intake, PET, persistence snapshots, specialist routing, clinician workflow,
follow-up inbox, case replay, and forecast ledger on the authoritative identifier map.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from src.medical.fhir.intake import load_fixture_envelope
from src.medical.forecast.baseline import compute_personal_baseline
from src.medical.forecast.constants import HBA1C_LOINC
from src.medical.forecast.service import MedxForecastService
from src.medical.synthetic_case.constants import (
    DEMO06_CASE_ID,
    DEMO06_PATIENT_ID,
    FIXTURE_ORIGINAL,
    WORKFLOW_FINDING_ID,
)
from src.medical.synthetic_case.service import SyntheticCaseService
from src.medical.task_router.models import RouteOutcome

REVIEWED_REFERENCE_COMMIT = "db7ab5cd72eac9304340dfe474f337250ea4d058"


def recorded_repo_state() -> Dict[str, str]:
    """Capture HEAD and working tree for handoff evidence."""
    from src.medical.synthetic_case.baseline import VERIFIED_MAIN_COMMIT

    head = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    status = subprocess.check_output(["git", "status", "--porcelain"], text=True).strip()
    return {
        "head": head,
        "working_tree": "clean" if not status else "dirty",
        "reviewed_reference_commit": REVIEWED_REFERENCE_COMMIT,
        "verified_main_commit": VERIFIED_MAIN_COMMIT,
    }


def _latest_original_intake_key(svc: SyntheticCaseService) -> str:
    rows = svc._handoff.connection().execute(
        """
        SELECT intake_key FROM synthetic_case_handoff
        WHERE case_id=? AND consumer='pet_source_revision' AND state='completed'
        ORDER BY created_at ASC LIMIT 1;
        """,
        (DEMO06_CASE_ID,),
    ).fetchone()
    if rows is None:
        raise RuntimeError("original intake handoff not completed")
    return str(rows["intake_key"])


@dataclass
class VerificationStep:
    name: str
    ok: bool
    detail: Dict[str, Any] = field(default_factory=dict)


@dataclass
class VerificationReport:
    passed: bool
    steps: List[VerificationStep]
    repo: Dict[str, str]
    fixtures_via_separate_projections: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "passed": self.passed,
            "repo": self.repo,
            "steps": [
                {"name": s.name, "ok": s.ok, **({"detail": s.detail} if s.detail else {})}
                for s in self.steps
            ],
            "fixtures_via_separate_projections": list(self.fixtures_via_separate_projections),
        }


class MedxCrossFeatureVerification:
    """Executable integration scenario — synthetic data only."""

    def __init__(self, svc: Optional[SyntheticCaseService] = None) -> None:
        self._svc = svc or SyntheticCaseService()

    def run(self) -> VerificationReport:
        steps: List[VerificationStep] = []
        separate_fixtures = [
            "POST /api/medx/fhir/intake/demo06 (in-memory intake reset)",
            "POST /api/medx/workflow/seed-demo (standalone workflow seed)",
            "medx_forecast_demo.py PET seed (patient-synthetic-forecast-001)",
            "S3M_MEDX_DEMO_DB personal baseline demo observations",
        ]
        repo = recorded_repo_state()
        svc = self._svc

        svc.reset_case()
        steps.append(VerificationStep("reset_demo06", True))

        partial = svc.import_envelope(load_fixture_envelope(str(FIXTURE_ORIGINAL)), process_handoff=False)
        pending = svc._handoff.pending_count()
        steps.append(
            VerificationStep(
                "handoff_pending_before_drain",
                pending > 0,
                {"handoff_pending": pending, "import_status": partial["import"]["status"]},
            )
        )
        drained = svc.process_pending_handoffs()
        steps.append(
            VerificationStep(
                "drain_handoff_consumers",
                drained["pending"] == 0 and drained["failed"] == 0,
                drained,
            )
        )

        intake_key = _latest_original_intake_key(svc)
        snapshot_out = svc.issue_trusted_evidence_snapshot(intake_key=intake_key)
        steps.append(
            VerificationStep(
                "issue_server_evidence_snapshot",
                bool(snapshot_out.get("snapshot_id")),
                snapshot_out,
            )
        )

        route_out = svc.route_deterministic_specialist(
            snapshot_id=str(snapshot_out["snapshot_id"]),
            conclusion_text=str(snapshot_out.get("conclusion_excerpt") or ""),
        )
        steps.append(
            VerificationStep(
                "deterministic_specialist_routing",
                route_out.get("outcome") == RouteOutcome.COMPLETED,
                route_out,
            )
        )

        finding = svc.get_cited_finding()
        revision_id = str(finding["revision_id"])
        svc.record_clinician_review(expected_revision_id=revision_id)
        closed = svc.close_follow_up_with_evidence()
        steps.append(
            VerificationStep(
                "clinician_review_and_obligation_close",
                closed["obligation"]["status"] == "closed",
                {"finding_id": WORKFLOW_FINDING_ID},
            )
        )

        checkpoint = svc.record_pre_amendment_checkpoint()
        checkpoint_id = str(checkpoint["checkpoint_id"])
        cp_commit = svc.forecast_checkpoint_commit_seq(intake_key=intake_key)
        forecast_svc = MedxForecastService(svc._pet_evidence_service())
        principal = svc.demo_principal()
        baseline_at_cp = compute_personal_baseline(
            svc._profile,
            tenant_id=principal.tenant_id,
            patient_id=DEMO06_PATIENT_ID,
            evidence_checkpoint_commit_seq=cp_commit,
            persist=False,
        )
        forecast = forecast_svc.issue_forecast(
            principal,
            patient_id=DEMO06_PATIENT_ID,
            evidence_checkpoint_commit_seq=cp_commit,
        )
        import json

        forecast_evidence = forecast_svc._store.current_evidence_for_patient(
            tenant_id=principal.tenant_id,
            patient_id=DEMO06_PATIENT_ID,
            as_of_commit=cp_commit,
        )
        hba1c_values: List[float] = []
        for row in forecast_evidence:
            payload = row.get("payload")
            if payload is None:
                payload = json.loads(str(row.get("payload_json") or "{}"))
            if str((payload or {}).get("loinc") or "") != HBA1C_LOINC:
                continue
            val = (payload or {}).get("quantity", {}).get("value")
            if val is not None:
                hba1c_values.append(float(val))
        steps.append(
            VerificationStep(
                "forecast_and_baseline_share_fenced_pet_evidence",
                bool(hba1c_values)
                and int(baseline_at_cp.get("sample_count") or 0) >= 1
                and forecast.get("forecast") is not None,
                {
                    "checkpoint_commit_seq": cp_commit,
                    "baseline_sample_count": baseline_at_cp.get("sample_count"),
                    "forecast_score": (forecast.get("forecast") or {}).get("score"),
                    "hba1c_at_checkpoint": hba1c_values,
                },
            )
        )

        amended = svc.import_amended_fixture()
        steps.append(
            VerificationStep(
                "import_amendment",
                amended["import"]["status"] == "committed",
                {"idempotent_replay": amended["import"].get("idempotent_replay")},
            )
        )

        state = svc.unified_state()
        obligation = state.get("follow_up_obligation") or {}
        from src.medical.follow_up.service import get_follow_up_inbox_service

        inbox = get_follow_up_inbox_service().list_inbox(
            viewer_id="care-team-radiologist",
            role="clinician",
            patient_id=DEMO06_PATIENT_ID,
        )
        inbox_items = inbox.get("items") or []
        steps.append(
            VerificationStep(
                "amendment_reopens_obligation_with_prior_closure",
                obligation.get("status") == "open"
                and bool(obligation.get("prior_closure_snapshots"))
                and obligation.get("reopen_kind") == "recommendation_changed",
                {
                    "inbox_count": len(inbox_items),
                    "prior_closure_snapshots": len(obligation.get("prior_closure_snapshots") or []),
                    "why_open": obligation.get("why_open"),
                },
            )
        )

        replay = svc.historical_snapshot_at_checkpoint(checkpoint_id)
        chart = replay.get("chart") or {}
        steps.append(
            VerificationStep(
                "historical_replay_pre_amendment_closed_state",
                chart.get("task", {}).get("status") == "closed"
                and WORKFLOW_FINDING_ID in (chart.get("findings") or {}),
                {"checkpoint_id": checkpoint_id},
            )
        )

        tenant_isolation = svc.verify_cross_tenant_external_id_isolation(seed=42)
        steps.append(
            VerificationStep(
                "two_tenants_same_external_id_isolated",
                tenant_isolation.get("isolated") is True,
                tenant_isolation,
            )
        )

        revoke = svc.verify_snapshot_revocation_blocks_routing(
            snapshot_id=str(snapshot_out["snapshot_id"]),
            forecast_commit_seq=cp_commit,
        )
        steps.append(
            VerificationStep(
                "access_revocation_before_historical_snapshot_retrieval",
                revoke.get("routing_blocked") is True and revoke.get("replay_redacted") is True,
                revoke,
            )
        )

        restart_ok = svc.verify_process_restart_persistence()
        steps.append(VerificationStep("process_restart", restart_ok.get("ok") is True, restart_ok))

        passed = all(s.ok for s in steps)
        return VerificationReport(
            passed=passed,
            steps=steps,
            repo=repo,
            fixtures_via_separate_projections=separate_fixtures,
        )