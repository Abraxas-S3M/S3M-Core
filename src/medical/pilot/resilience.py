"""Operational resilience probes for synthetic pilot environment (Prompt 26)."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Any, Dict, List

from src.medical.fhir.intake import import_fhir_bundle_envelope, load_fixture_envelope
from src.medical.fhir.store import get_intake_store, clear_intake_store_singleton
from src.medical.handoff.eval_synthetic_cases import build_case_grant_revocation
from src.medical.handoff.routing_arbitration import arbitrate_specialist_producer
from src.medical.pilot.store_layout import PilotStoreLayout
from src.medical.persistence.migrations import CURRENT_SCHEMA_VERSION
from src.medical.persistence.store import MedxPersistenceStore, clear_medx_store_singleton
from src.medical.synthetic_case.constants import FIXTURE_ORIGINAL
from src.medical.synthetic_case.service import SyntheticCaseService, get_synthetic_case_service
from src.medical.workflow.findings_service import get_findings_workflow_service
from src.medical.workflow.principal_adapter import to_pet_principal
from src.medical.pilot.clinician_track import pilot_clinician_principal


class ResilienceBattery:
    def __init__(self, layout: PilotStoreLayout) -> None:
        self._layout = layout
        self._evidence: List[Dict[str, Any]] = []

    def _record(self, check_id: str, passed: bool, observed: Any, planned: str = "") -> Dict[str, Any]:
        row = {
            "check_id": check_id,
            "passed": passed,
            "observed": observed,
            "planned_work": planned or None,
        }
        self._evidence.append(row)
        return row

    def run_all(self) -> Dict[str, Any]:
        self._record_duplicate_delivery()
        self._record_restart_persistence()
        self._record_migration_recovery()
        self._record_interrupted_sync()
        self._record_stale_review()
        self._record_revoked_grants()
        self._record_site_isolation()
        passed = sum(1 for e in self._evidence if e["passed"])
        return {
            "checks": self._evidence,
            "passed": passed,
            "failed": len(self._evidence) - passed,
        }

    def _record_duplicate_delivery(self) -> None:
        clear_intake_store_singleton()
        store = get_intake_store()
        env = load_fixture_envelope(str(FIXTURE_ORIGINAL))
        from src.medical.fhir.intake import import_fhir_bundle_envelope

        first = import_fhir_bundle_envelope(env, store=store)
        second = import_fhir_bundle_envelope(env, store=store)
        body = second.to_dict() if hasattr(second, "to_dict") else {}
        second_status = str(second.status)
        ok = second_status == "committed" and bool(getattr(second, "idempotent_replay", False) or body.get("idempotent_replay"))
        self._record(
            "duplicate_delivery",
            ok,
            {"first": first.status, "second": second.status},
        )

    def _record_restart_persistence(self) -> None:
        path = self._layout.persistence_db
        clear_medx_store_singleton()
        store_a = MedxPersistenceStore(path)
        v1 = store_a.schema_version()
        store_a.close()
        store_b = MedxPersistenceStore(path)
        v2 = store_b.schema_version()
        store_b.close()
        self._record("restart_reopen", v1 == v2 == CURRENT_SCHEMA_VERSION, {"schema": v2})

    def _record_migration_recovery(self) -> None:
        path = self._layout.persistence_db
        conn = sqlite3.connect(path)
        try:
            conn.execute("UPDATE schema_version SET version = 0")
            conn.commit()
        finally:
            conn.close()
        clear_medx_store_singleton()
        recovered = MedxPersistenceStore(path)
        version = recovered.schema_version()
        recovered.close()
        self._record("migration_recovery", version == CURRENT_SCHEMA_VERSION, {"schema_after": version})

    def _record_interrupted_sync(self) -> None:
        get_synthetic_case_service.cache_clear()  # type: ignore[attr-defined]
        svc = SyntheticCaseService()
        svc.reset_case()
        env = load_fixture_envelope(str(FIXTURE_ORIGINAL))
        svc.import_envelope(env, process_handoff=False)
        processed = svc.process_pending_handoffs(stop_after="pet_source_revision")
        requeued = svc._handoff.requeue_failed(consumer="pet_source_revision")
        recovered_pending = svc.process_pending_handoffs()
        ok = (
            processed.get("failed", 0) >= 1
            and requeued >= 1
            and recovered_pending.get("completed", 0) >= 1
        )
        self._record("interrupted_sync", ok, {"first": processed, "recovery": recovered_pending})

    def _record_stale_review(self) -> None:
        from src.medical.pilot.clinician_track import ClinicianTrackRunner

        runner = ClinicianTrackRunner()
        runner._case.reset_case()
        runner._case.import_original_fixture()
        outcome = runner.stale_review_guard(wrong_revision="00000000-0000-0000-0000-000000000099")
        self._record("stale_review", bool(outcome.get("stale_rejected")), outcome)

    def _record_revoked_grants(self) -> None:
        built = build_case_grant_revocation()
        outcome = arbitrate_specialist_producer(
            built.contract,
            principal=built.runtime.principal,
            checkpoint_id=built.runtime.checkpoint_id,
            grant_revoked=True,
        )
        decision = outcome.routing.routing_decision
        denied = decision != "route_specialist_queue" or bool(outcome.routing.reasons)
        self._record(
            "revoked_grants",
            denied,
            {"routing_decision": decision, "reasons": list(outcome.routing.reasons)},
        )

    def _record_site_isolation(self) -> None:
        from src.medical.pilot.research_store import get_research_store, load_research_fixtures

        store = get_research_store()
        for row in load_research_fixtures():
            store.register_aggregate(row)
        alpha = store.site_isolated_view(site_id="research-site-alpha", cohort_id="cohort-demo06-pulm-nodule")
        beta = store.site_isolated_view(site_id="research-site-beta", cohort_id="cohort-demo06-pulm-nodule")
        ok = alpha.get("found") and beta.get("found") and alpha["aggregate"]["site_id"] != beta["aggregate"]["site_id"]
        self._record("access_isolation_between_sites", ok, {"alpha_site": alpha.get("site_id"), "beta_site": beta.get("site_id")})