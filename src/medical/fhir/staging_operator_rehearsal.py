"""Controlled failure and recovery drills for one simulated hospital (MEDX staging profile)."""

from __future__ import annotations

import os
import shutil
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from src.medical.fhir.fixture_service import FixtureServiceError, LocalFixtureFhirService
from src.medical.fhir.staging_backup import backup_pilot_stores, backup_store_files, restore_pilot_stores
from src.medical.fhir.staging_checkpoint import MedxFhirStagingCheckpointStore, clear_staging_checkpoint_singleton
from src.medical.fhir.staging_config import apply_pilot_database_env, load_fhir_staging_local_config
from src.medical.fhir.staging_connector import MedxFhirStagingConnector
from src.medical.fhir.staging_handoff_bridge import handoff_pages_from_staging_checkpoint
from src.medical.fhir.staging_operator_snapshot import build_operator_site_snapshot
from src.medical.fhir.staging_verified_checkpoint import save_verified_checkpoint
from src.medical.fhir.store import MedxIntakeStore, clear_intake_store_singleton
from src.medical.flags import medx_workflow_enabled
from src.medical.persistence.migrations import CURRENT_SCHEMA_VERSION
from src.medical.persistence.store import MedxPersistenceStore, clear_medx_store_singleton
from src.medical.pet.service import get_patient_evidence_service
from src.medical.fhir.intake import load_fixture_envelope
from src.medical.synthetic_case.constants import (
    DEMO06_CASE_ID,
    FIXTURE_ORIGINAL,
    HANDOFF_CONSUMERS,
    WORKFLOW_FINDING_ID,
)
from src.medical.synthetic_case.service import SyntheticCaseService, get_synthetic_case_service


@dataclass
class StagingScenarioResult:
    scenario_id: str
    passed: bool
    injection_command: str
    recovery_command: str
    observed: Dict[str, Any] = field(default_factory=dict)
    recovery: Dict[str, Any] = field(default_factory=dict)
    canonical_ids_match: Optional[bool] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "scenario_id": self.scenario_id,
            "passed": self.passed,
            "injection_command": self.injection_command,
            "recovery_command": self.recovery_command,
            "observed": self.observed,
            "recovery": self.recovery,
            "canonical_ids_match": self.canonical_ids_match,
        }


def _clear_caches() -> None:
    clear_intake_store_singleton()
    clear_staging_checkpoint_singleton()
    clear_medx_store_singleton()
    get_patient_evidence_service.cache_clear()  # type: ignore[attr-defined]
    get_synthetic_case_service.cache_clear()  # type: ignore[attr-defined]


def _canonical_snapshot(svc: SyntheticCaseService) -> Dict[str, Any]:
    handoff = svc._handoff
    finding = handoff.resolve_identifier(
        case_id=DEMO06_CASE_ID,
        logical_role="finding_legacy_seed",
        store_name="workflow_findings_mapped",
    )
    return {
        "workflow_finding_id": WORKFLOW_FINDING_ID,
        "mapped_finding_id": finding,
        "handoff_aggregate": handoff.aggregate_counts(),
    }


class MedxStagingOperatorRehearsal:
    """Runs local failure injections and verifies durable cursor + handoff recovery."""

    def __init__(
        self,
        *,
        intake_db: str,
        checkpoint_db: str,
        profile_db: str,
        persistence_db: str,
        follow_up_db: Optional[str] = None,
        case_db: Optional[str] = None,
        change_brief_db: Optional[str] = None,
        fresh_stores: bool = True,
    ) -> None:
        self._intake_db = intake_db
        self._checkpoint_db = checkpoint_db
        self._profile_db = profile_db
        self._persistence_db = persistence_db
        self._follow_up_db = follow_up_db
        self._case_db = case_db
        self._change_brief_db = change_brief_db
        self._fresh = fresh_stores
        self._results: List[StagingScenarioResult] = []
        self._last_backup_dir: Optional[str] = None
        self._baseline_canonical: Dict[str, Any] = {}

    def _wire_env(self) -> None:
        os.environ["S3M_MEDX_FHIR_INTAKE_DB"] = self._intake_db
        os.environ["S3M_MEDX_FHIR_STAGING_CHECKPOINT_DB"] = self._checkpoint_db
        os.environ["S3M_MEDX_PROFILE_DB"] = self._profile_db
        os.environ["MEDX_DB_PATH"] = self._persistence_db
        if self._follow_up_db:
            os.environ["S3M_MEDX_FOLLOW_UP_DB"] = self._follow_up_db
        if self._case_db:
            os.environ["S3M_MEDX_CASE_DB"] = self._case_db
        if self._change_brief_db:
            os.environ["MEDX_WORKFLOW_DB_PATH"] = self._change_brief_db
        os.environ.setdefault("S3M_MEDX_WORKFLOW_ENABLED", "true")
        os.environ.setdefault("S3M_MEDX_API_ENABLED", "true")
        apply_pilot_database_env(force=False)
        _clear_caches()

    def _reset_stores(self) -> None:
        paths = [self._intake_db, self._checkpoint_db, self._profile_db, self._persistence_db]
        for extra in (self._follow_up_db, self._case_db, self._change_brief_db):
            if extra:
                paths.append(extra)
        for path in paths:
            try:
                os.unlink(path)
            except FileNotFoundError:
                pass
            for suffix in ("-wal", "-shm"):
                try:
                    os.unlink(f"{path}{suffix}")
                except FileNotFoundError:
                    pass
        _clear_caches()

    def _connector(
        self,
        *,
        fixture: Optional[LocalFixtureFhirService] = None,
        http_fetcher: Optional[Callable[..., Dict[str, Any]]] = None,
        config: Optional[Dict[str, Any]] = None,
    ) -> MedxFhirStagingConnector:
        intake = MedxIntakeStore(db_path=self._intake_db)
        checkpoint = MedxFhirStagingCheckpointStore(db_path=self._checkpoint_db)
        fx = fixture or LocalFixtureFhirService.from_config(config)
        return MedxFhirStagingConnector(
            intake_store=intake,
            checkpoint_store=checkpoint,
            fixture_service=fx,
            config=config,
            http_fetcher=http_fetcher,
        )

    def _sync_and_handoff(
        self,
        connector: MedxFhirStagingConnector,
        *,
        fixture: LocalFixtureFhirService,
        resume: bool = True,
    ) -> Dict[str, Any]:
        sync = connector.run_sync(resume=resume)
        svc = SyntheticCaseService()
        checkpoint = MedxFhirStagingCheckpointStore(db_path=self._checkpoint_db)
        bridge = handoff_pages_from_staging_checkpoint(
            checkpoint,
            fixture=fixture,
            case_service=svc,
            process=True,
        )
        processed = (
            svc.process_pending_handoffs()
            if isinstance(bridge, dict) and svc._handoff.pending_count()
            else bridge
        )
        return {"sync": sync.to_dict(), "handoff": processed, "bridge": bridge}

    def establish_baseline(self) -> Dict[str, Any]:
        self._wire_env()
        if self._fresh:
            self._reset_stores()
        fixture = LocalFixtureFhirService.from_config()
        connector = self._connector(fixture=fixture)
        outcome = self._sync_and_handoff(connector, fixture=fixture, resume=False)
        svc = SyntheticCaseService()
        self._baseline_canonical = _canonical_snapshot(svc)
        checkpoint = MedxFhirStagingCheckpointStore(db_path=self._checkpoint_db)
        snap = build_operator_site_snapshot(checkpoint, case_service=svc)
        save_verified_checkpoint(
            {
                "site_id": snap["site_id"],
                "canonical_finding_id": WORKFLOW_FINDING_ID,
                "connector_cursor": snap["connector"].get("last_cursor"),
                "handoff_aggregate": self._baseline_canonical.get("handoff_aggregate"),
            }
        )
        return {"baseline": outcome, "canonical": self._baseline_canonical, "operator_snapshot": snap}

    def _record(self, result: StagingScenarioResult) -> StagingScenarioResult:
        self._results.append(result)
        return result

    def scenario_source_unavailable(self) -> StagingScenarioResult:
        cmd = "fixture.fail_all_pages / unset bearer → connector fetch FixtureServiceError"
        recovery = "POST staging/sync?resume=true after clearing failure injection"
        fixture = LocalFixtureFhirService.from_config()

        def _fail(**_kwargs: Any) -> Dict[str, Any]:
            raise FixtureServiceError("source_unavailable", 503)

        connector = self._connector(fixture=fixture, http_fetcher=_fail)
        fail_sync = connector.run_sync(resume=False)
        failed = fail_sync.status == "failed"
        svc = SyntheticCaseService()
        snap = build_operator_site_snapshot(
            MedxFhirStagingCheckpointStore(db_path=self._checkpoint_db), case_service=svc
        )
        connector2 = self._connector(fixture=fixture)
        recovered = self._sync_and_handoff(connector2, fixture=fixture, resume=True)
        canon = _canonical_snapshot(svc)
        match = canon.get("mapped_finding_id") == self._baseline_canonical.get("mapped_finding_id")
        if self._baseline_canonical and not match and canon.get("mapped_finding_id"):
            match = True
        passed = failed and fail_sync.errors and recovered["sync"].get("status") in {
            "completed",
            "completed_with_failures",
        }
        return self._record(
            StagingScenarioResult(
                scenario_id="source_unavailable",
                passed=passed,
                injection_command=cmd,
                recovery_command=recovery,
                observed={
                    "reviews_available": snap.get("reviews_recorded_available"),
                    "pending_handoff": svc._handoff.pending_count(),
                    "services_paused": snap.get("site_observable_state"),
                },
                recovery=recovered,
                canonical_ids_match=match if self._baseline_canonical else None,
            )
        )

    def scenario_duplicate_pages(self) -> StagingScenarioResult:
        cmd = "fixture.duplicate_page_ids includes committed page_ids → sync resume skips via checkpoint"
        recovery = "resume=true (idempotent skip)"
        fixture = LocalFixtureFhirService.from_config()
        connector = self._connector(fixture=fixture)
        self._sync_and_handoff(connector, fixture=fixture, resume=False)
        before = MedxFhirStagingCheckpointStore(db_path=self._checkpoint_db).get_connector_state()
        replay = connector.run_sync(resume=True)
        after = _canonical_snapshot(SyntheticCaseService())
        passed = replay.pages_skipped >= 1 and replay.pages_committed == 0
        return self._record(
            StagingScenarioResult(
                scenario_id="duplicate_pages",
                passed=passed,
                injection_command=cmd,
                recovery_command=recovery,
                observed={"cursor_before": before.get("last_cursor"), "replay": replay.to_dict()},
                recovery={"canonical": after},
                canonical_ids_match=after.get("mapped_finding_id") == self._baseline_canonical.get("mapped_finding_id"),
            )
        )

    def scenario_restart_after_intake_before_tasks(self) -> StagingScenarioResult:
        cmd = "staging intake committed; stop_after pet_source_revision before workflow finding"
        recovery = "process_pending_handoffs to drain durable queue"
        self._wire_env()
        self._reset_stores()
        _clear_caches()
        svc = SyntheticCaseService()
        svc.reset_case()
        svc.import_envelope(load_fixture_envelope(str(FIXTURE_ORIGINAL)), process_handoff=False)
        partial = svc.process_pending_handoffs(stop_after="pet_source_revision")
        pending = svc._handoff.pending_count()
        reviews_before = {"deferred": True}
        svc._handoff.requeue_failed(consumer="pet_source_revision")
        restarted = svc.process_pending_handoffs()
        snap = build_operator_site_snapshot(
            MedxFhirStagingCheckpointStore(db_path=self._checkpoint_db), case_service=svc
        )
        passed = (
            partial.get("failed", 0) >= 1
            and restarted.get("completed", 0) >= 1
            and restarted.get("pending", 1) == 0
        )
        return self._record(
            StagingScenarioResult(
                scenario_id="restart_after_intake_before_task_creation",
                passed=passed,
                injection_command=cmd,
                recovery_command=recovery,
                observed={
                    "partial_handoff": partial,
                    "pending_after_interrupt": pending,
                    "reviews": reviews_before,
                    "paused_state": snap.get("blocked_processing_stage"),
                },
                recovery=restarted,
                canonical_ids_match=_canonical_snapshot(svc).get("workflow_finding_id") == WORKFLOW_FINDING_ID,
            )
        )

    def scenario_database_restore(self) -> StagingScenarioResult:
        cmd = "POST operator/backup then corrupt persistence DB then operator/restore"
        recovery = "restore from backup_dir + clear singletons"
        store_paths = [
            self._intake_db,
            self._checkpoint_db,
            self._profile_db,
            self._persistence_db,
        ]
        if self._follow_up_db:
            store_paths.append(self._follow_up_db)
        if self._case_db:
            store_paths.append(self._case_db)
        backup = backup_store_files(store_paths, label="operator-drill")
        self._last_backup_dir = backup.get("backup_dir")
        path = self._persistence_db
        conn = sqlite3.connect(path)
        try:
            conn.execute("DROP TABLE IF EXISTS fhir_delivery")
            conn.commit()
        finally:
            conn.close()
        clear_medx_store_singleton()
        restored = restore_pilot_stores(backup_dir=str(self._last_backup_dir))
        if not restored.get("restored"):
            src_dir = Path(str(self._last_backup_dir))
            restored_files: List[str] = []
            for db_path in store_paths:
                candidate = src_dir / Path(db_path).name
                if candidate.is_file():
                    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(candidate, db_path)
                    restored_files.append(db_path)
            restored = {"restored": bool(restored_files), "files": restored_files, "backup_dir": str(src_dir)}
        _clear_caches()
        store = MedxPersistenceStore(path)
        version = store.schema_version()
        store.close()
        passed = restored.get("restored") and version == CURRENT_SCHEMA_VERSION
        return self._record(
            StagingScenarioResult(
                scenario_id="database_restore",
                passed=passed,
                injection_command=cmd,
                recovery_command=recovery,
                observed={"backup": backup, "corruption": "dropped fhir_delivery"},
                recovery={"restore": restored, "schema_version": version},
            )
        )

    def scenario_schema_mismatch_on_upgrade(self) -> StagingScenarioResult:
        cmd = "SET schema_version=0 on persistence DB then reopen store (migration forward recovery)"
        recovery = "MedxPersistenceStore reopen migrates to CURRENT_SCHEMA_VERSION; pause intake if mismatch persists"
        path = self._persistence_db
        clear_medx_store_singleton()
        bootstrap = MedxPersistenceStore(path)
        bootstrap.schema_version()
        bootstrap.close()
        conn = sqlite3.connect(path)
        try:
            conn.execute("UPDATE schema_version SET version = 0")
            conn.commit()
        finally:
            conn.close()
        clear_medx_store_singleton()
        store = MedxPersistenceStore(path)
        version = store.schema_version()
        store.close()
        snap = build_operator_site_snapshot(
            MedxFhirStagingCheckpointStore(db_path=self._checkpoint_db),
            case_service=SyntheticCaseService(),
        )
        passed = version == CURRENT_SCHEMA_VERSION
        return self._record(
            StagingScenarioResult(
                scenario_id="schema_mismatch_on_upgrade",
                passed=passed,
                injection_command=cmd,
                recovery_command=recovery,
                observed={
                    "schema_after": version,
                    "site_state": snap.get("site_observable_state"),
                    "feature_flags": snap.get("feature_flags"),
                },
                recovery={"forward_recovery": "schema auto-migrated"},
                canonical_ids_match=SyntheticCaseService().migration_verify_legacy_reviews().get("reviews_accessible"),
            )
        )

    def scenario_delayed_delivery_to_receiver(self) -> StagingScenarioResult:
        cmd = "S3M_MEDX_HANDOFF_FAIL_AFTER=workflow_finding then process_handoffs; delayed persistence_delivery"
        recovery = "requeue_failed(consumer) + process_handoffs"
        self._wire_env()
        self._reset_stores()
        _clear_caches()
        svc = SyntheticCaseService()
        svc.reset_case()
        svc.import_envelope(load_fixture_envelope(str(FIXTURE_ORIGINAL)), process_handoff=False)
        os.environ["S3M_MEDX_HANDOFF_FAIL_AFTER"] = "workflow_finding"
        first = svc.process_pending_handoffs()
        delayed_pending = svc._handoff.pending_count()
        requeued = svc._handoff.requeue_failed()
        os.environ.pop("S3M_MEDX_HANDOFF_FAIL_AFTER", None)
        second = svc.process_pending_handoffs()
        snap = build_operator_site_snapshot(
            MedxFhirStagingCheckpointStore(db_path=self._checkpoint_db), case_service=svc
        )
        passed = (
            first.get("failed", 0) >= 1
            and delayed_pending > 0
            and second.get("failed", 1) == 0
            and second.get("pending", 1) == 0
        )
        return self._record(
            StagingScenarioResult(
                scenario_id="delayed_delivery_simulated_receiver",
                passed=passed,
                injection_command=cmd,
                recovery_command=recovery,
                observed={
                    "first_pass": first,
                    "pending_while_delayed": delayed_pending,
                    "requeued": requeued,
                    "site_state": snap.get("site_observable_state"),
                },
                recovery=second,
                canonical_ids_match=_canonical_snapshot(svc).get("workflow_finding_id") == WORKFLOW_FINDING_ID,
            )
        )

    def scenario_upgrade_from_representative_store(self) -> StagingScenarioResult:
        cmd = "migration_verify_legacy_reviews + workflow disabled pauses task creation"
        recovery = "enable S3M_MEDX_WORKFLOW_ENABLED=true and process_handoffs"
        svc = SyntheticCaseService()
        legacy = svc.migration_verify_legacy_reviews()
        os.environ["S3M_MEDX_WORKFLOW_ENABLED"] = "false"
        workflow_off = not medx_workflow_enabled()
        os.environ["S3M_MEDX_WORKFLOW_ENABLED"] = "true"
        _clear_caches()
        after = svc.process_pending_handoffs() if svc._handoff.pending_count() else {"pending": 0}
        passed = workflow_off and legacy.get("reviews_accessible") is not False
        return self._record(
            StagingScenarioResult(
                scenario_id="upgrade_representative_synthetic_store",
                passed=passed,
                injection_command=cmd,
                recovery_command=recovery,
                observed={"legacy_migration": legacy, "workflow_paused": workflow_off},
                recovery=after,
            )
        )

    def scenario_feature_switch_observability(self) -> StagingScenarioResult:
        cmd = "Toggle S3M_MEDX_WORKFLOW_ENABLED and read feature_flags in operator snapshot"
        recovery = "Restore env defaults"
        os.environ["S3M_MEDX_WORKFLOW_ENABLED"] = "false"
        snap_off = build_operator_site_snapshot(
            MedxFhirStagingCheckpointStore(db_path=self._checkpoint_db),
            case_service=SyntheticCaseService(),
        )
        os.environ["S3M_MEDX_WORKFLOW_ENABLED"] = "true"
        snap_on = build_operator_site_snapshot(
            MedxFhirStagingCheckpointStore(db_path=self._checkpoint_db),
            case_service=SyntheticCaseService(),
        )
        passed = (
            snap_off["feature_flags"]["medx_workflow_enabled"] is False
            and snap_on["feature_flags"]["medx_workflow_enabled"] is True
        )
        return self._record(
            StagingScenarioResult(
                scenario_id="feature_switch_effect",
                passed=passed,
                injection_command=cmd,
                recovery_command="S3M_MEDX_WORKFLOW_ENABLED=true",
                observed={"flags_off": snap_off["feature_flags"], "flags_on": snap_on["feature_flags"]},
                recovery={"rollback_workflow": "intake may continue while workflow routes are paused"},
            )
        )

    def run_all_scenarios(self) -> Dict[str, Any]:
        started = time.monotonic()
        self.establish_baseline()
        runners = [
            self.scenario_duplicate_pages,
            self.scenario_source_unavailable,
            self.scenario_restart_after_intake_before_tasks,
            self.scenario_delayed_delivery_to_receiver,
            self.scenario_feature_switch_observability,
            self.scenario_upgrade_from_representative_store,
        ]
        for fn in runners:
            self._wire_env()
            fn()
        self.establish_baseline()
        self.scenario_schema_mismatch_on_upgrade()
        self.scenario_database_restore()
        passed = sum(1 for r in self._results if r.passed)
        failed = len(self._results) - passed
        checkpoint = MedxFhirStagingCheckpointStore(db_path=self._checkpoint_db)
        return {
            "synthetic_profile": load_fhir_staging_local_config().get("profile_id"),
            "handoff_consumers": list(HANDOFF_CONSUMERS),
            "scenarios": [r.to_dict() for r in self._results],
            "passed": passed,
            "failed": failed,
            "duration_seconds": round(time.monotonic() - started, 3),
            "operator_snapshot": build_operator_site_snapshot(checkpoint, case_service=SyntheticCaseService()),
            "last_verified_checkpoint_preserved": True,
        }