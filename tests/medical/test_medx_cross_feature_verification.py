"""Cross-feature MEDX verification checkpoint — demo06 authoritative path."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Generator

import pytest

from src.medical.fhir.store import clear_intake_store_singleton
from src.medical.persistence.store import clear_medx_store_singleton
from src.medical.synthetic_case.service import get_synthetic_case_service
from src.medical.synthetic_case.verification import (
    REVIEWED_REFERENCE_COMMIT,
    MedxCrossFeatureVerification,
    recorded_repo_state,
)


@pytest.fixture
def medx_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[Path, None, None]:
    root = tmp_path / "dbs"
    root.mkdir()
    monkeypatch.setenv("S3M_MEDX_WORKFLOW_ENABLED", "true")
    monkeypatch.setenv("S3M_MEDX_API_ENABLED", "true")
    monkeypatch.setenv("S3M_MEDX_PROFILE_DB", str(root / "profile.db"))
    monkeypatch.setenv("S3M_MEDX_FHIR_INTAKE_DB", str(root / "fhir_intake.db"))
    monkeypatch.setenv("S3M_MEDX_FOLLOW_UP_DB", str(root / "follow_up.db"))
    monkeypatch.setenv("S3M_MEDX_CASE_DB", str(root / "case.db"))
    monkeypatch.setenv("MEDX_DB_PATH", str(root / "persistence.db"))
    monkeypatch.setenv("MEDX_WORKFLOW_DB_PATH", str(root / "change_brief.db"))
    clear_medx_store_singleton()
    clear_intake_store_singleton()
    get_synthetic_case_service.cache_clear()  # type: ignore[attr-defined]
    yield root
    get_synthetic_case_service.cache_clear()  # type: ignore[attr-defined]


def test_recorded_repo_state_documents_head() -> None:
    state = recorded_repo_state()
    assert len(state["head"]) == 40
    assert state["working_tree"] in {"clean", "dirty"}
    assert state["reviewed_reference_commit"] == REVIEWED_REFERENCE_COMMIT


@pytest.mark.slow
def test_cross_feature_verification_scenario(medx_env: Path) -> None:
    del medx_env
    report = MedxCrossFeatureVerification().run()
    assert report.passed, report.to_dict()
    names = {s.name for s in report.steps}
    expected = {
        "reset_demo06",
        "handoff_pending_before_drain",
        "drain_handoff_consumers",
        "issue_server_evidence_snapshot",
        "deterministic_specialist_routing",
        "clinician_review_and_obligation_close",
        "forecast_and_baseline_share_fenced_pet_evidence",
        "import_amendment",
        "amendment_reopens_obligation_with_prior_closure",
        "historical_replay_pre_amendment_closed_state",
        "two_tenants_same_external_id_isolated",
        "access_revocation_before_historical_snapshot_retrieval",
        "process_restart",
    }
    assert expected.issubset(names)
