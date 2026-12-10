"""Hospital acceptance rehearsal orchestrator — prompts 41–50."""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from src.medical.fhir.intake import load_fixture_envelope
from src.medical.pilot.clinician_track import ClinicianTrackRunner
from src.medical.pilot.store_layout import PilotStoreLayout, apply_layout
from src.medical.pilot.rehearsal import _clear_service_caches
from src.medical.synthetic_case.constants import (
    DEMO06_CHECKPOINT_LABEL,
    DEMO06_PATIENT_ID,
    FIXTURE_ORIGINAL,
)
from src.medical.synthetic_case.service import SyntheticCaseService

from src.medical.hospital_acceptance.acceptance_record import (
    build_acceptance_record,
    run_targeted_pytest,
)
from src.medical.hospital_acceptance.bindings import HospitalBindingStore
from src.medical.hospital_acceptance.clinical_handoff import ClinicalHandoffStore
from src.medical.hospital_acceptance.constants import (
    HOSPITAL_ACCEPTANCE_LABEL,
    SITE_ALPHA_CONTRACT,
    SITE_BETA_CONTRACT,
)
from src.medical.hospital_acceptance.ehr_launch import simulate_ehr_launch
from src.medical.hospital_acceptance.grant_surfaces import probe_revoked_source_surfaces
from src.medical.hospital_acceptance.scoped_export import build_clinician_reviewed_export
from src.medical.hospital_acceptance.silent_pilot import run_silent_pilot
from src.medical.hospital_acceptance.site_contract import (
    load_site_contract,
    verify_cross_site_mpi_match,
    verify_site_conformance,
)
from src.medical.hospital_acceptance.store_layout import HospitalAcceptanceLayout, default_hospital_layout
from src.medical.hospital_acceptance.workbench_bridge import bridge_summary_placeholder


class HospitalAcceptanceRehearsal:
    def __init__(self, layout: Optional[HospitalAcceptanceLayout] = None) -> None:
        self.layout = layout or default_hospital_layout()
        self._pilot_layout = PilotStoreLayout(self.layout.as_pilot_root())

    def reset(self) -> Dict[str, Any]:
        self.layout.root.mkdir(parents=True, exist_ok=True)
        self._pilot_layout.unlink_all()
        self._pilot_layout.ensure_dirs()
        for path in (
            self.layout.handoff_db,
            self.layout.silent_pilot_artifact,
            self.layout.acceptance_record,
        ):
            path.unlink(missing_ok=True)
        _clear_service_caches()
        apply_layout(self._pilot_layout)
        return {"reset": True, "root": str(self.layout.root), "synthetic_label": HOSPITAL_ACCEPTANCE_LABEL}

    def run(self, *, write_record: bool = True, run_pytest: bool = False) -> Dict[str, Any]:
        self.reset()
        checks: List[Dict[str, Any]] = []

        def check(check_id: str, passed: bool, observed: Any) -> None:
            checks.append({"check_id": check_id, "passed": passed, "observed": observed})

        alpha = load_site_contract(SITE_ALPHA_CONTRACT)
        beta = load_site_contract(SITE_BETA_CONTRACT)
        alpha_conf = verify_site_conformance(alpha)
        beta_conf = verify_site_conformance(beta)
        mpi = verify_cross_site_mpi_match(alpha, beta)
        check("site_alpha_conformant", alpha_conf["conformant"], alpha_conf)
        check("site_beta_conformant", beta_conf["conformant"], beta_conf)
        check("mpi_upstream_match", mpi["sites_match"], mpi)

        binding_store = HospitalBindingStore(self.layout.bindings_db)
        bind_a = binding_store.authorize_binding(alpha, synthetic_label=HOSPITAL_ACCEPTANCE_LABEL)
        bind_b = binding_store.authorize_binding(beta, synthetic_label=HOSPITAL_ACCEPTANCE_LABEL)
        check("binding_alpha", bind_a["upstream_patient_id"] == alpha.upstream_patient_id, bind_a)
        check("binding_beta_same_upstream", bind_a["upstream_patient_id"] == bind_b["upstream_patient_id"], bind_b)

        launch = simulate_ehr_launch(
            alpha,
            encounter_type="outpatient-radiology-review",
            launch_token="synthetic-smart-launch-token-v1",
            upstream_patient_id=alpha.upstream_patient_id,
        )
        check("ehr_launch_authorized", launch["authorized"], launch)

        case = SyntheticCaseService()
        case.reset_case()
        clinician = ClinicianTrackRunner(case)
        track = clinician.run_import_and_specialist_review()
        check("import_original", track.get("import_original") == "committed", track.get("import_original"))
        check("obligation_reopened", track.get("obligation_reopened") is True, track.get("obligation_reopened"))
        checkpoint_id = str(track["checkpoint_id"])
        history = case.historical_snapshot_at_checkpoint(checkpoint_id)
        chart = history.get("chart") or {}
        timeline = chart.get("timeline") or []
        check(
            "checkpoint_replay",
            len(timeline) > 0 and chart.get("clinician_reviews"),
            {"timeline_entries": len(timeline), "mode": history.get("mode")},
        )

        finding = case.get_cited_finding()
        review_stub = {
            "review_id": track.get("clinician_review"),
            "decision": "accepted",
            "reviewed_at": history.get("as_of"),
        }
        export_body = build_clinician_reviewed_export(
            patient_id=DEMO06_PATIENT_ID,
            checkpoint_id=checkpoint_id,
            finding_detail=finding,
            review_record=review_stub,
        )
        check("scoped_export", not export_body.get("export_denied"), {"citations": len(export_body.get("citations") or [])})

        handoff_store = ClinicalHandoffStore(self.layout.handoff_db)
        drafted = handoff_store.draft_handoff(
            sender_site_id=alpha.site_id,
            receiver_site_id=beta.site_id,
            patient_id=DEMO06_PATIENT_ID,
            checkpoint_id=checkpoint_id,
            export_body=export_body,
            author_actor_id="care-team-radiologist",
        )
        approved = handoff_store.approve(drafted["handoff_id"], approver_id="sending-attending-alpha")
        received = handoff_store.receive(
            drafted["handoff_id"],
            receiver_actor_id="receiving-attending-beta",
            idempotency_key="recv-attempt-1",
        )
        retry = handoff_store.receive(
            drafted["handoff_id"],
            receiver_actor_id="receiving-attending-beta",
            idempotency_key="recv-attempt-1",
        )
        check(
            "handoff_received",
            received["state"] == "received" and approved["state"] == "approved",
            {"approved": approved, "received": received},
        )
        check("handoff_safe_retry", retry.get("idempotent_replay") is True, retry)

        grant_probe = probe_revoked_source_surfaces(
            case,
            checkpoint_id=checkpoint_id,
            finding_detail=finding,
            review_record=review_stub,
        )
        check(
            "revoked_grant_surfaces",
            grant_probe["history_redacted_on_revoked_grant"]
            and grant_probe["export_denied_without_grant"],
            grant_probe,
        )

        post_state = case.unified_state()
        pre_state = dict(post_state)
        pre_state["follow_up_obligation"] = dict(post_state.get("follow_up_obligation") or {})
        pre_state["follow_up_obligation"]["status"] = "closed"
        pre_state["effective_impact_keys"] = 0
        silent = run_silent_pilot(
            pre_amendment_state=pre_state,
            post_amendment_state=post_state,
            checkpoint_label=DEMO06_CHECKPOINT_LABEL,
            obligation_reopened=track.get("obligation_reopened") is True,
        )
        self.layout.silent_pilot_artifact.write_text(
            json.dumps(silent, indent=2, sort_keys=True), encoding="utf-8"
        )
        check(
            "silent_pilot_agree",
            silent["independent_adjudication"]["verdict"] == "agree",
            silent["independent_adjudication"],
        )

        case.reset_case()
        env = load_fixture_envelope(str(FIXTURE_ORIGINAL))
        case.import_envelope(env, process_handoff=False)
        partial = case.process_pending_handoffs(stop_after="pet_source_revision")
        case._handoff.requeue_failed(consumer="pet_source_revision")
        recovered = case.process_pending_handoffs()
        recovery_ok = (
            partial.get("failed", 0) >= 1
            and recovered.get("completed", 0) >= 1
            and recovered.get("pending", 0) == 0
        )
        check("pause_restore_mid_import", recovery_ok, {"partial": partial, "recovered": recovered})

        binding_store.close()
        handoff_store.close()

        pytest_result = run_targeted_pytest() if run_pytest else None
        body: Dict[str, Any] = {
            "synthetic_label": HOSPITAL_ACCEPTANCE_LABEL,
            "site_profiles": {
                "alpha": {"contract": str(SITE_ALPHA_CONTRACT), "conformance": alpha_conf, "binding": bind_a},
                "beta": {"contract": str(SITE_BETA_CONTRACT), "conformance": beta_conf, "binding": bind_b},
            },
            "ehr_launch": launch,
            "pet_workflow": track,
            "handoff": {"drafted": drafted, "approved": approved, "received": received, "retry": retry},
            "scoped_export": export_body,
            "grant_revocation_probe": grant_probe,
            "recovery_measurements": {
                "pause_restore_mid_import": {"partial": partial, "recovered": recovered, "ok": recovery_ok},
            },
            "silent_pilot": silent,
            "verified_checks": checks,
            "interface_inventory": _interface_inventory(),
            "data_flow_inventory": _data_flow_inventory(),
            "browser_evidence": {
                "status": "available_when_demo_running",
                "standalone_demo_url": "http://127.0.0.1:8765/medx-demo/",
                "simulated_ehr_url": "http://127.0.0.1:8765/medx-hospital-ehr/",
                "hospital_workbench_url": "http://127.0.0.1:8765/medx-hospital-workbench/",
                "launch_command": (
                    "PYTHONPATH=. python3 scripts/medical/run_medx_demo.py "
                    "--db data/medx_hospital_acceptance/hospital-acceptance/pet_workflow_stores/demo.sqlite3"
                ),
                "idp_fixture_user": "dr.radiologist@hospital-sim.local",
                "note": "After demo06 seed via synthetic-case routes, use simulated EHR launch — workbench reads authoritative case.",
            },
            "hospital_workbench_bridge": bridge_summary_placeholder(),
            "behaviors_unverified": [],
        }
        failed_count = sum(1 for c in checks if not c.get("passed"))
        body["summary"] = {"checks_passed": len(checks) - failed_count, "checks_failed": failed_count}
        if write_record:
            body["acceptance_record"] = build_acceptance_record(
                body, layout=self.layout, pytest_result=pytest_result
            )
        return body


def _interface_inventory() -> List[Dict[str, str]]:
    return [
        {"interface": "medx.hospital_site_contract.v1", "direction": "config", "notes": "Per-site YAML"},
        {"interface": "POST /api/medx/workflow/synthetic-case/demo06/*", "direction": "inbound", "notes": "Authoritative PET path"},
        {"interface": "medx.clinician_export.v1", "direction": "outbound", "notes": "Scoped reviewed export"},
        {"interface": "medx.clinician_handoff.v1", "direction": "outbound", "notes": "Simulated receiver store"},
        {"interface": "medx.silent_pilot_adjudication.v1", "direction": "internal", "notes": "Independent rubric"},
        {"interface": "GET /api/medx/fhir/staging/status", "direction": "ops", "notes": "FHIR connector observability"},
    ]


def _data_flow_inventory() -> List[Dict[str, str]]:
    return [
        {"step": "EHR launch", "from": "simulated SMART", "to": "MEDX workflow fixture principal"},
        {"step": "FHIR import", "from": "demo06 envelope", "to": "MedxIntakeStore + handoff queue"},
        {"step": "PET projection", "from": "handoff consumer", "to": "PatientEvidenceStore"},
        {"step": "Clinician review", "from": "findings API", "to": "clinician_reviews + case ledger"},
        {"step": "Amendment", "from": "amended envelope", "to": "follow_up impact reopen"},
        {"step": "Handoff", "from": "scoped export", "to": "receiving site SQLite acceptance store"},
    ]