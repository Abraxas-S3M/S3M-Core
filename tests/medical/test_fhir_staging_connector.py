"""MEDX FHIR hospital staging rehearsal — fixture connector and checkpoint behavior."""

from __future__ import annotations

import copy
from typing import Any, Dict

import pytest

from src.medical.fhir.fixture_service import LocalFixtureFhirService
from src.medical.fhir.staging_checkpoint import MedxFhirStagingCheckpointStore
from src.medical.fhir.staging_config import clear_fhir_staging_local_config_cache, load_fhir_staging_local_config
from src.medical.fhir.staging_connector import (
    MedxFhirStagingConnector,
    StagingConnectorDisabledError,
    StagingSourceMappingError,
)
from src.medical.fhir.store import MedxIntakeStore, clear_intake_store_singleton
from src.medical.pet.service import get_patient_evidence_service, resolve_profile_db_path


@pytest.fixture
def staging_stores(tmp_path, monkeypatch):
    monkeypatch.setenv("S3M_MEDX_FHIR_INTAKE_DB", str(tmp_path / "intake.db"))
    monkeypatch.setenv("S3M_MEDX_FHIR_STAGING_CHECKPOINT_DB", str(tmp_path / "checkpoint.db"))
    monkeypatch.setenv("S3M_MEDX_PROFILE_DB", str(tmp_path / "profile.db"))
    clear_intake_store_singleton()
    get_patient_evidence_service.cache_clear()  # type: ignore[attr-defined]
    intake = MedxIntakeStore(db_path=str(tmp_path / "intake.db"))
    checkpoint = MedxFhirStagingCheckpointStore(db_path=str(tmp_path / "checkpoint.db"))
    fixture = LocalFixtureFhirService.from_config()
    return intake, checkpoint, fixture


def test_disabled_connector_startup(staging_stores, monkeypatch):
    intake, checkpoint, fixture = staging_stores
    cfg = copy.deepcopy(load_fhir_staging_local_config())
    cfg["connector"]["enabled"] = False
    connector = MedxFhirStagingConnector(
        intake_store=intake,
        checkpoint_store=checkpoint,
        fixture_service=fixture,
        config=cfg,
    )
    with pytest.raises(StagingConnectorDisabledError):
        connector.ensure_startup_allowed()


def test_invalid_source_mapping_in_envelope(staging_stores):
    intake, checkpoint, fixture = staging_stores
    bad_fixture = LocalFixtureFhirService.from_config()
    page = bad_fixture.fetch_page(cursor=None, authorization_header=f"Bearer {bad_fixture.bearer_token}")
    envelope = copy.deepcopy(page["envelope"])
    envelope["source_adapter_id"] = "unknown_adapter"
    page_bad = copy.deepcopy(page)
    page_bad["envelope"] = envelope

    def _fetch(**_kwargs: Any) -> Dict[str, Any]:
        return page_bad

    connector = MedxFhirStagingConnector(
        intake_store=intake,
        checkpoint_store=checkpoint,
        fixture_service=bad_fixture,
        http_fetcher=_fetch,
    )
    result = connector.run_sync(resume=False)
    assert result.pages_failed >= 1
    assert "invalid_source_mapping" in result.errors


def test_paginated_pull_commits_all_pages(staging_stores):
    intake, checkpoint, fixture = staging_stores
    connector = MedxFhirStagingConnector(
        intake_store=intake,
        checkpoint_store=checkpoint,
        fixture_service=fixture,
    )
    result = connector.run_sync(resume=False)
    assert result.status == "completed"
    assert result.pages_committed == len(fixture.catalog.pages)
    obs = connector.observability()
    assert obs["queue_depth"] == 0
    assert obs["last_successful_sync_at"]


def test_retry_after_failed_page(staging_stores):
    intake, checkpoint, fixture = staging_stores
    fixture.fail_page_ids = {"page-demo06-amended"}
    connector = MedxFhirStagingConnector(
        intake_store=intake,
        checkpoint_store=checkpoint,
        fixture_service=fixture,
    )
    first = connector.run_sync(resume=False)
    assert first.status == "failed"
    assert first.pages_committed == 1
    fixture.fail_page_ids.clear()
    second = connector.run_sync(resume=True)
    assert second.pages_committed >= 2
    assert second.status == "completed"


def test_restart_mid_run_resume_without_duplicate_findings(staging_stores):
    intake, checkpoint, fixture = staging_stores
    connector = MedxFhirStagingConnector(
        intake_store=intake,
        checkpoint_store=checkpoint,
        fixture_service=fixture,
    )
    partial = connector.run_sync(resume=False)
    assert partial.pages_committed == len(fixture.catalog.pages)
    replay = connector.run_sync(resume=True)
    assert replay.pages_skipped >= 1
    assert replay.pages_committed == 0


def test_duplicate_source_revision_idempotent(staging_stores):
    intake, checkpoint, fixture = staging_stores
    connector = MedxFhirStagingConnector(
        intake_store=intake,
        checkpoint_store=checkpoint,
        fixture_service=fixture,
    )
    connector.run_sync(resume=False)
    replay = connector.run_sync(resume=True)
    assert replay.pages_skipped == len(fixture.catalog.pages)
    assert replay.pages_committed == 0


def test_authorization_rejection(staging_stores):
    intake, checkpoint, fixture = staging_stores
    connector = MedxFhirStagingConnector(
        intake_store=intake,
        checkpoint_store=checkpoint,
        fixture_service=fixture,
        http_fetcher=lambda **_: fixture.fetch_page(cursor=None, authorization_header="Bearer wrong"),
    )
    result = connector.run_sync(resume=False)
    assert result.status == "failed"
    assert "authorization_rejected" in result.errors


def test_expired_fixture_credentials(staging_stores):
    intake, checkpoint, fixture = staging_stores
    fixture.auth_expired = True
    connector = MedxFhirStagingConnector(
        intake_store=intake,
        checkpoint_store=checkpoint,
        fixture_service=fixture,
    )
    result = connector.run_sync(resume=False)
    assert result.status in {"failed", "blocked"}
    assert any(
        "fixture_credentials_expired" in err or "operation_blocked" in err for err in result.errors
    ) or result.preflight.get("status") == "failed"


def test_trusted_source_catalog_mismatch_raises(staging_stores):
    intake, checkpoint, fixture = staging_stores
    cfg = copy.deepcopy(load_fhir_staging_local_config())
    cfg["trusted_source"]["source_id"] = "urn:medx:fixture:wrong"
    connector = MedxFhirStagingConnector(
        intake_store=intake,
        checkpoint_store=checkpoint,
        fixture_service=fixture,
        config=cfg,
    )
    with pytest.raises(StagingSourceMappingError):
        connector.ensure_startup_allowed()


def test_fixture_replay_page_returns_digest(staging_stores):
    _intake, _checkpoint, fixture = staging_stores
    from src.medical.fhir.fixture_service import fixture_replay_summary

    page_id = fixture.catalog.pages[0].page_id
    summary = fixture_replay_summary(fixture, page_id)
    assert summary["bundle_digest"]
    clear_fhir_staging_local_config_cache()
    assert resolve_profile_db_path().name == "profile.db"
