"""MEDX hospital staging operator rehearsal — site states, measurements, and failure drills."""

from __future__ import annotations

import json

import pytest

from src.medical.fhir.staging_checkpoint import MedxFhirStagingCheckpointStore, clear_staging_checkpoint_singleton
from src.medical.fhir.staging_config import clear_fhir_staging_local_config_cache
from src.medical.fhir.staging_operator_constants import SITE_STATES
from src.medical.fhir.staging_operator_rehearsal import MedxStagingOperatorRehearsal
from src.medical.fhir.staging_operator_snapshot import build_operator_site_snapshot
from src.medical.fhir.staging_verified_checkpoint import load_verified_checkpoint, save_verified_checkpoint
from src.medical.fhir.store import clear_intake_store_singleton
from src.medical.persistence.store import clear_medx_store_singleton
from src.medical.pet.service import get_patient_evidence_service
from src.medical.synthetic_case.constants import WORKFLOW_FINDING_ID
from src.medical.synthetic_case.service import get_synthetic_case_service


@pytest.fixture
def staging_operator_env(tmp_path, monkeypatch):
    db = tmp_path / "stores"
    db.mkdir()
    paths = {
        "intake": str(db / "intake.db"),
        "checkpoint": str(db / "checkpoint.db"),
        "profile": str(db / "profile.db"),
        "persistence": str(db / "persistence.db"),
        "follow_up": str(db / "follow_up.db"),
        "case": str(db / "case.db"),
        "change_brief": str(db / "change_brief.db"),
        "verified": str(db / "verified.json"),
    }
    monkeypatch.setenv("S3M_MEDX_FHIR_INTAKE_DB", paths["intake"])
    monkeypatch.setenv("S3M_MEDX_FHIR_STAGING_CHECKPOINT_DB", paths["checkpoint"])
    monkeypatch.setenv("S3M_MEDX_PROFILE_DB", paths["profile"])
    monkeypatch.setenv("MEDX_DB_PATH", paths["persistence"])
    monkeypatch.setenv("S3M_MEDX_FOLLOW_UP_DB", paths["follow_up"])
    monkeypatch.setenv("S3M_MEDX_CASE_DB", paths["case"])
    monkeypatch.setenv("MEDX_WORKFLOW_DB_PATH", paths["change_brief"])
    monkeypatch.setenv("S3M_MEDX_STAGING_VERIFIED_CHECKPOINT", paths["verified"])
    monkeypatch.setenv("S3M_MEDX_WORKFLOW_ENABLED", "true")
    monkeypatch.setenv("S3M_MEDX_API_ENABLED", "true")
    clear_fhir_staging_local_config_cache()
    clear_intake_store_singleton()
    clear_staging_checkpoint_singleton()
    clear_medx_store_singleton()
    get_patient_evidence_service.cache_clear()  # type: ignore[attr-defined]
    get_synthetic_case_service.cache_clear()  # type: ignore[attr-defined]
    yield paths


def test_operator_snapshot_site_states(staging_operator_env):
    drill = MedxStagingOperatorRehearsal(
        intake_db=staging_operator_env["intake"],
        checkpoint_db=staging_operator_env["checkpoint"],
        profile_db=staging_operator_env["profile"],
        persistence_db=staging_operator_env["persistence"],
        follow_up_db=staging_operator_env["follow_up"],
        case_db=staging_operator_env["case"],
        change_brief_db=staging_operator_env["change_brief"],
    )
    established = drill.establish_baseline()
    snap = established["operator_snapshot"]
    assert snap["site_id"] == "site-synthetic-hospital-01"
    assert snap["site_observable_state"] in SITE_STATES
    assert "source_freshness_seconds" in snap["per_site_measurements"]
    assert snap["workflow_finding_id"] == WORKFLOW_FINDING_ID
    assert snap["available_actions"]


def test_verified_checkpoint_preserved_on_failure(staging_operator_env):
    save_verified_checkpoint({"site_id": "site-synthetic-hospital-01", "canonical_finding_id": WORKFLOW_FINDING_ID})
    drill = MedxStagingOperatorRehearsal(
        intake_db=staging_operator_env["intake"],
        checkpoint_db=staging_operator_env["checkpoint"],
        profile_db=staging_operator_env["profile"],
        persistence_db=staging_operator_env["persistence"],
        follow_up_db=staging_operator_env["follow_up"],
        case_db=staging_operator_env["case"],
        change_brief_db=staging_operator_env["change_brief"],
        fresh_stores=True,
    )
    drill.scenario_database_restore()
    preserved = load_verified_checkpoint(path=staging_operator_env["verified"])
    assert preserved.get("canonical_finding_id") == WORKFLOW_FINDING_ID


def test_full_operator_scenario_battery(staging_operator_env):
    drill = MedxStagingOperatorRehearsal(
        intake_db=staging_operator_env["intake"],
        checkpoint_db=staging_operator_env["checkpoint"],
        profile_db=staging_operator_env["profile"],
        persistence_db=staging_operator_env["persistence"],
        follow_up_db=staging_operator_env["follow_up"],
        case_db=staging_operator_env["case"],
        change_brief_db=staging_operator_env["change_brief"],
    )
    result = drill.run_all_scenarios()
    assert result["failed"] == 0, json.dumps(result["scenarios"], indent=2)
    for row in result["scenarios"]:
        assert row["injection_command"]
        assert row["recovery_command"]


def test_paused_connector_state(staging_operator_env, monkeypatch):
    cp = MedxFhirStagingCheckpointStore(db_path=staging_operator_env["checkpoint"])
    snap = build_operator_site_snapshot(cp)
    assert snap["site_observable_state"] in SITE_STATES
