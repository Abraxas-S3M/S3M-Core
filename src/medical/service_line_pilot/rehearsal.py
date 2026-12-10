"""Service-line pilot rehearsal orchestrator — prompts 51–59."""

from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Optional

from src.medical.fhir.intake import load_fixture_envelope
from src.medical.hospital_acceptance.bindings import HospitalBindingStore
from src.medical.hospital_acceptance.clinical_handoff import ClinicalHandoffStore
from src.medical.hospital_acceptance.constants import SITE_ALPHA_CONTRACT, SITE_BETA_CONTRACT
from src.medical.hospital_acceptance.site_contract import (
    load_site_contract,
    verify_cross_site_mpi_match,
    verify_site_conformance,
)
from src.medical.pilot.rehearsal import _clear_service_caches
from src.medical.pilot.store_layout import PilotStoreLayout, apply_layout
from src.medical.service_line_pilot.browser_evidence import capture_browser_acceptance
from src.medical.service_line_pilot.connected_workflow import (
    run_connected_clinical_path,
    run_grant_revocation_probe,
    run_interrupted_import_recovery,
    run_site_isolation_probe,
)
from src.medical.service_line_pilot.constants import PROMPT_SCOPE, SCENARIO_CONNECTED, SERVICE_LINE_LABEL
from src.medical.service_line_pilot.duplicate_guard import assert_no_duplicate_growth, snapshot_entity_counts
from src.medical.service_line_pilot.operational_scorecard import build_operational_scorecard, write_operational_scorecard
from src.medical.service_line_pilot.release_package import verify_offline_release_package
from src.medical.service_line_pilot.release_record import build_release_record, run_targeted_pytest
from src.medical.service_line_pilot.store_layout import ServiceLinePilotLayout, default_service_line_layout
from src.medical.synthetic_case.constants import DEMO06_PATIENT_ID, FIXTURE_AMENDED, FIXTURE_ORIGINAL
from src.medical.synthetic_case.service import SyntheticCaseService


class ServiceLinePilotRehearsal:
    def __init__(self, layout: Optional[ServiceLinePilotLayout] = None) -> None:
        self.layout = layout or default_service_line_layout()

    def reset(self) -> Dict[str, Any]:
        self.layout.root.mkdir(parents=True, exist_ok=True)
        pilot = PilotStoreLayout(self.layout.as_pilot_root())
        pilot.unlink_all()
        pilot.ensure_dirs()
        for path in (
            self.layout.release_record,
            self.layout.operational_scorecard,
            self.layout.browser_acceptance,
            self.layout.package_verification,
            self.layout.handoff_db,
            self.layout.bindings_db,
            self.layout.silent_pilot_artifact,
            self.layout.acceptance_record,
        ):
            path.unlink(missing_ok=True)
        _clear_service_caches()
        apply_layout(pilot)
        return {"reset": True, "root": str(self.layout.root), "synthetic_label": SERVICE_LINE_LABEL}

    def run(
        self,
        *,
        scenario: str = SCENARIO_CONNECTED,
        patient_locale: str = "en",
        write_record: bool = True,
        run_pytest: bool = False,
    ) -> Dict[str, Any]:
        if scenario != SCENARIO_CONNECTED:
            raise ValueError(f"unknown scenario: {scenario}")

        self.reset()
        checks: List[Dict[str, Any]] = []

        def check(check_id: str, passed: bool, observed: Any) -> None:
            checks.append({"check_id": check_id, "passed": passed, "observed": observed})

        package = verify_offline_release_package()
        self.layout.package_verification.write_text(
            json.dumps(package, indent=2, sort_keys=True), encoding="utf-8"
        )
        check("offline_release_package", package["ok"], {"verified": package["verified_count"]})

        alpha = load_site_contract(SITE_ALPHA_CONTRACT)
        beta = load_site_contract(SITE_BETA_CONTRACT)
        alpha_conf = verify_site_conformance(alpha)
        beta_conf = verify_site_conformance(beta)
        mpi = verify_cross_site_mpi_match(alpha, beta)
        check("site_alpha_conformant", alpha_conf["conformant"], alpha_conf)
        check("site_beta_conformant", beta_conf["conformant"], beta_conf)
        check("mpi_upstream_match", mpi["sites_match"], mpi)

        binding_store = HospitalBindingStore(self.layout.bindings_db)
        binding_store.authorize_binding(alpha, synthetic_label=SERVICE_LINE_LABEL)
        binding_store.authorize_binding(beta, synthetic_label=SERVICE_LINE_LABEL)
        binding_store.close()

        handoff_store = ClinicalHandoffStore(self.layout.handoff_db)
        case = SyntheticCaseService()

        connected = run_connected_clinical_path(
            case,
            alpha=alpha,
            beta=beta,
            handoff_store=handoff_store,
            patient_locale=patient_locale,
        )
        check("ehr_launch_episode", connected["hospital_launch"].get("episode_open"), connected["hospital_launch"])
        check("obligation_reopened", connected.get("obligation_reopened") is True, connected.get("obligation_reopened"))
        check(
            "referral_received",
            connected["checkpoint_reconstruction"].get("handoff_state") == "received",
            connected["checkpoint_reconstruction"],
        )
        check(
            "shift_coverage",
            connected["shift_coverage"].get("accountable_after") == "dr-oncall-covering",
            connected["shift_coverage"],
        )
        check(
            "patient_response_recorded",
            bool(connected.get("patient_response_recorded")),
            {"locale": patient_locale},
        )
        check(
            "task_closed_with_evidence",
            connected.get("task_closed_with_evidence") == "closed",
            connected.get("task_closed_with_evidence"),
        )
        check(
            "checkpoint_reconstruction",
            connected["checkpoint_reconstruction"].get("timeline_entries", 0) > 0,
            connected["checkpoint_reconstruction"],
        )

        finding = case.get_cited_finding()
        grant = run_grant_revocation_probe(
            case,
            checkpoint_id=str(connected["checkpoint_id"]),
            finding=finding,
            review_stub={"review_id": connected.get("clinician_review"), "decision": "accepted"},
        )
        check(
            "grant_revocation_surfaces",
            grant.get("history_redacted_on_revoked_grant")
            and grant.get("export_denied_without_grant"),
            grant,
        )

        isolation = run_site_isolation_probe()
        check("two_site_isolation", isolation.get("isolated") is True, isolation)

        follow_db = os.environ.get("S3M_MEDX_FOLLOW_UP_DB", "")
        counts_after_first = snapshot_entity_counts(
            follow_up_db=follow_db,
            handoff_db=str(self.layout.handoff_db),
            patient_id=DEMO06_PATIENT_ID,
        )

        recovery = run_interrupted_import_recovery(case)
        check("interrupted_import_recovery", recovery.get("ok"), recovery)

        from src.medical.service_line_pilot.idempotent_import import duplicate_import_after_recovery

        idempotent = duplicate_import_after_recovery(case)
        check(
            "idempotent_import_replay",
            idempotent.get("idempotent_replay") is True,
            idempotent,
        )
        counts_after_recovery = snapshot_entity_counts(
            follow_up_db=follow_db,
            handoff_db=str(self.layout.handoff_db),
            patient_id=DEMO06_PATIENT_ID,
        )
        dup = assert_no_duplicate_growth(counts_after_first, counts_after_recovery)
        check("no_duplicate_entities_after_recovery", dup["ok"], dup)

        browser = capture_browser_acceptance()
        self.layout.browser_acceptance.write_text(
            json.dumps(browser, indent=2, sort_keys=True), encoding="utf-8"
        )
        check("browser_acceptance", browser.get("ok"), browser)

        simulation_inputs = {
            "fixture_digests": {
                "original": _digest_file(FIXTURE_ORIGINAL),
                "amended": _digest_file(FIXTURE_AMENDED),
                "site_alpha": package["verified_artifacts"][0]["sha256"]
                if package.get("verified_artifacts")
                else None,
            },
            "patient_locale": patient_locale,
            "scenario": scenario,
        }
        scorecard_body = build_operational_scorecard(
            connected=connected,
            simulation_inputs=simulation_inputs,
            package_verification=package,
        )
        write_operational_scorecard(self.layout.operational_scorecard, scorecard_body)
        check("operational_scorecard", scorecard_body["metrics"].get("case_events_total", 0) >= 1, scorecard_body["metrics"])

        handoff_store.close()

        failed = sum(1 for c in checks if not c.get("passed"))
        body: Dict[str, Any] = {
            "synthetic_label": SERVICE_LINE_LABEL,
            "scenario": scenario,
            "prompt_scope": PROMPT_SCOPE,
            "package_verification": package,
            "approved_site_policy_versions": {
                "site_alpha": alpha.contract_version,
                "site_beta": beta.contract_version,
                "access_lifecycle": "medx_access_lifecycle_policy_v1",
                "silent_pilot_protocol": "medx_imaging_followup_silent_pilot_protocol_v1",
            },
            "connected_workflow": connected,
            "recovery_path": recovery,
            "duplicate_guard": dup,
            "site_isolation": isolation,
            "grant_revocation_probe": grant,
            "browser_evidence": browser,
            "operational_scorecard": scorecard_body,
            "verified_checks": checks,
            "verified_workflows": [
                "simulated_ehr_launch",
                "demo06_cited_report_review",
                "amendment_obligation_reopen",
                "receiving_team_referral",
                "shift_coverage_transfer",
                "patient_companion_response",
                "close_with_reviewed_evidence",
                "checkpoint_replay",
                "interrupted_import_recovery",
            ],
            "observed_defects": [],
            "summary": {"checks_passed": len(checks) - failed, "checks_failed": failed},
        }

        pytest_result = run_targeted_pytest() if run_pytest else None
        if write_record:
            body["release_record"] = build_release_record(
                body,
                layout=self.layout,
                scenario=scenario,
                pytest_result=pytest_result,
            )
        return body


def _digest_file(path) -> str:
    import hashlib
    from pathlib import Path

    p = Path(path)
    return hashlib.sha256(p.read_bytes()).hexdigest()