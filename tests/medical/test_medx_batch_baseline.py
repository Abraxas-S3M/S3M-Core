"""MEDX batch baseline gate — demo06 cross-feature + isolation (Prompt 30 handoff)."""

from __future__ import annotations

from pathlib import Path
from typing import Generator

import pytest

from src.medical.fhir.store import clear_intake_store_singleton
from src.medical.persistence.store import clear_medx_store_singleton
from src.medical.synthetic_case.baseline import (
    VERIFIED_MAIN_COMMIT,
    MedxBatchBaseline,
    demo06_fixture_versions,
)
from src.medical.synthetic_case.service import get_synthetic_case_service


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


def test_demo06_fixture_digests_stable() -> None:
    versions = demo06_fixture_versions()
    assert len(versions["demo06_original.envelope.json"]) == 64
    assert len(versions["demo06_amended.envelope.json"]) == 64


def test_batch_baseline_scenario(medx_env: Path) -> None:
    del medx_env
    report = MedxBatchBaseline().run()
    assert report.verified_main_commit == VERIFIED_MAIN_COMMIT
    assert report.passed, report.to_dict()
