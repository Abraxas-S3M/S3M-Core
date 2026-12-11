"""MEDX FHIR staging site integration contracts, preflight, and overlap workflow."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Dict, Tuple

import pytest

from src.medical.fhir.fixture_service import FixtureServiceError, LocalFixtureFhirService
from src.medical.fhir.site_integration_contract import clear_site_contract_cache
from src.medical.fhir.staging_checkpoint import MedxFhirStagingCheckpointStore
from src.medical.fhir.staging_config import clear_fhir_staging_local_config_cache, load_fhir_staging_local_config
from src.medical.fhir.staging_connector import MedxFhirStagingConnector
from src.medical.fhir.staging_preflight import run_overlap_observation_workflow, run_staging_preflight
from src.medical.fhir.store import MedxIntakeStore, clear_intake_store_singleton


def _site_config(
    *,
    site_id: str,
    catalog_path: str,
    trusted_source_id: str,
    contract_path: str,
    patient_grants: list[str] | None = None,
) -> Dict[str, Any]:
    cfg = copy.deepcopy(load_fhir_staging_local_config())
    cfg["site_integration_contract_path"] = contract_path
    cfg["pilot"]["site_id"] = site_id
    cfg["trusted_source"]["source_id"] = trusted_source_id
    cfg["fixture_service"]["catalog_path"] = catalog_path
    if patient_grants is not None:
        cfg["pilot"]["patient_grants"] = patient_grants
    return cfg


@pytest.fixture
def staging_stores(tmp_path, monkeypatch):
    monkeypatch.setenv("S3M_MEDX_FHIR_INTAKE_DB", str(tmp_path / "intake.db"))
    monkeypatch.setenv("S3M_MEDX_FHIR_STAGING_CHECKPOINT_DB", str(tmp_path / "checkpoint.db"))
    clear_intake_store_singleton()
    intake = MedxIntakeStore(db_path=str(tmp_path / "intake.db"))
    checkpoint = MedxFhirStagingCheckpointStore(db_path=str(tmp_path / "checkpoint.db"))
    clear_site_contract_cache()
    clear_fhir_staging_local_config_cache()
    return intake, checkpoint


def _hospital_01() -> Tuple[Dict[str, Any], LocalFixtureFhirService]:
    cfg = _site_config(
        site_id="site-synthetic-hospital-01",
        catalog_path="fixtures/medical/fhir/staging_rehearsal/catalog.json",
        trusted_source_id="urn:medx:fixture:hospital-sim-local-01",
        contract_path="configs/medical/fhir_sites/site-synthetic-hospital-01.contract.yaml",
    )
    return cfg, LocalFixtureFhirService.from_config(cfg)


def _hospital_02() -> Tuple[Dict[str, Any], LocalFixtureFhirService]:
    cfg = _site_config(
        site_id="site-synthetic-hospital-02",
        catalog_path="fixtures/medical/fhir/staging_rehearsal_hospital_02/catalog.json",
        trusted_source_id="urn:medx:fixture:hospital-sim-local-02",
        contract_path="configs/medical/fhir_sites/site-synthetic-hospital-02.contract.yaml",
        patient_grants=["patient-demo-07"],
    )
    return cfg, LocalFixtureFhirService.from_config(cfg)


def test_preflight_passes_site_01(staging_stores):
    _intake, checkpoint = staging_stores
    cfg, fixture = _hospital_01()
    result = run_staging_preflight(config=cfg, fixture_service=fixture, checkpoint_store=checkpoint)
    assert result.status == "passed"
    assert "interaction.read.DiagnosticReport" in result.verified_capability_ids
    row = checkpoint.get_site_conformance("site-synthetic-hospital-01")
    assert row["verified_contract_version"] == result.configured_contract_version
    assert row["conformance_digest"] == result.conformance_digest


def test_preflight_passes_site_02_observation_lane(staging_stores):
    _intake, checkpoint = staging_stores
    cfg, fixture = _hospital_02()
    result = run_staging_preflight(config=cfg, fixture_service=fixture, checkpoint_store=checkpoint)
    assert result.status == "passed"
    assert "interaction.read.DiagnosticReport" not in result.verified_capability_ids
    advertised = set(result.advertised_capability_ids)
    assert "interaction.read.Observation" in advertised


def test_missing_required_capability_blocks_sync_only(staging_stores):
    intake, checkpoint = staging_stores
    cfg, fixture = _hospital_01()
    fixture.catalog.capability_statement["advertised_capabilities"] = [
        c
        for c in fixture.catalog.capability_statement["advertised_capabilities"]
        if c["id"] != "interaction.read.DiagnosticReport"
    ]

    class _NoDiagnosticReport(LocalFixtureFhirService):
        def replay_page(self, page_id: str, *, authorization_header):  # type: ignore[no-untyped-def]
            body = super().replay_page(page_id, authorization_header=authorization_header)
            env = copy.deepcopy(body["envelope"])
            env["bundle"]["entry"] = [
                e
                for e in env["bundle"]["entry"]
                if (e.get("resource") or {}).get("resourceType") != "DiagnosticReport"
            ]
            out = copy.deepcopy(body)
            out["envelope"] = env
            return out

    fixture = _NoDiagnosticReport(catalog=fixture.catalog, bearer_token=fixture.bearer_token)
    pre = run_staging_preflight(config=cfg, fixture_service=fixture, checkpoint_store=checkpoint, persist=False)
    assert pre.status == "failed"
    assert "paginated_sync" in pre.blocked_operations
    assert pre.remediation

    connector = MedxFhirStagingConnector(
        intake_store=intake,
        checkpoint_store=checkpoint,
        fixture_service=fixture,
        config=cfg,
    )
    sync = connector.run_sync(resume=False)
    assert sync.status == "blocked"


def test_unsupported_resource_rejected_at_intake(staging_stores):
    intake, checkpoint = staging_stores
    cfg, fixture = _hospital_02()
    run_staging_preflight(config=cfg, fixture_service=fixture, checkpoint_store=checkpoint)
    connector = MedxFhirStagingConnector(
        intake_store=intake,
        checkpoint_store=checkpoint,
        fixture_service=fixture,
        config=cfg,
    )
    bad = LocalFixtureFhirService.from_config(cfg)
    page = bad.fetch_page(cursor=None, authorization_header=f"Bearer {bad.bearer_token}")
    envelope = copy.deepcopy(page["envelope"])
    bundle = envelope["bundle"]
    bundle["entry"].append(
        {
            "fullUrl": "urn:uuid:bad-condition",
            "resource": {
                "resourceType": "Condition",
                "id": "cond-1",
                "meta": {"versionId": "1"},
                "subject": {"reference": "Patient/patient-demo-07"},
            },
        }
    )

    def _fetch(**_kwargs: Any) -> Dict[str, Any]:
        payload = copy.deepcopy(page)
        payload["envelope"] = envelope
        return payload

    connector = MedxFhirStagingConnector(
        intake_store=intake,
        checkpoint_store=checkpoint,
        fixture_service=bad,
        config=cfg,
        http_fetcher=_fetch,
    )
    result = connector.run_sync(resume=False)
    assert "unsupported_resource_type:Condition" in result.errors


def test_changed_paging_contract_fails_preflight(staging_stores, tmp_path):
    _intake, checkpoint = staging_stores
    cfg, fixture = _hospital_01()
    contract_src = tmp_path / "contract.yaml"
    raw = Path("configs/medical/fhir_sites/site-synthetic-hospital-01.contract.yaml").read_text(
        encoding="utf-8"
    ).replace("cursor_opaque", "offset_token")
    contract_src.write_text(raw)
    cfg_mut = copy.deepcopy(cfg)
    cfg_mut["site_integration_contract_path"] = str(contract_src)
    result = run_staging_preflight(
        config=cfg_mut,
        fixture_service=fixture,
        checkpoint_store=checkpoint,
        persist=False,
    )
    assert result.status == "failed"
    assert any("pagination" in f.capability_id for f in result.findings)


def test_malformed_fixture_response_blocks_preflight(staging_stores):
    _intake, checkpoint = staging_stores
    cfg, fixture = _hospital_01()

    class _Broken(LocalFixtureFhirService):
        def replay_page(self, page_id: str, *, authorization_header):  # type: ignore[no-untyped-def]
            raise FixtureServiceError("malformed_fixture_response", 502)

    broken = _Broken(
        catalog=fixture.catalog,
        bearer_token=fixture.bearer_token,
    )
    result = run_staging_preflight(config=cfg, fixture_service=broken, checkpoint_store=checkpoint, persist=False)
    assert result.status == "failed"
    assert result.remediation


def test_restart_after_preflight_commits_with_receipt(staging_stores):
    intake, checkpoint = staging_stores
    cfg, fixture = _hospital_01()
    connector = MedxFhirStagingConnector(
        intake_store=intake,
        checkpoint_store=checkpoint,
        fixture_service=fixture,
        config=cfg,
    )
    first = connector.run_sync(resume=False)
    assert first.status == "completed"
    assert first.preflight.get("status") == "passed"
    second = connector.run_sync(resume=True)
    assert second.pages_skipped >= 1
    pc = checkpoint.get_page_checkpoint("page-demo06-original")
    assert pc is not None
    tx = intake.get_transaction(pc.intake_key)
    assert tx is not None
    receipt = json.loads(tx["payload_json"])["staging_intake_receipt"]
    assert receipt["configured_contract_version"]
    assert receipt["verified_contract_version"]


def test_contract_change_preserves_cursor_and_blocks_sync(staging_stores):
    intake, checkpoint = staging_stores
    cfg, fixture = _hospital_01()
    connector = MedxFhirStagingConnector(
        intake_store=intake,
        checkpoint_store=checkpoint,
        fixture_service=fixture,
        config=cfg,
    )
    connector.run_sync(resume=False, skip_preflight=True)
    cursor_before = checkpoint.get_connector_state()["last_cursor"]
    fixture.catalog.capability_statement["advertised_capabilities"] = [
        c
        for c in fixture.catalog.capability_statement["advertised_capabilities"]
        if c["id"] != "interaction.read.DiagnosticReport"
    ]
    run_staging_preflight(config=cfg, fixture_service=fixture, checkpoint_store=checkpoint)
    checkpoint.begin_contract_review(
        "site-synthetic-hospital-01",
        frozen_cursor=cursor_before,
        changes=["declared_profile_disappeared:DiagnosticReport"],
    )
    blocked = connector.run_sync(resume=True)
    assert blocked.status == "blocked"
    assert checkpoint.get_connector_state()["last_cursor"] == cursor_before


def test_overlap_workflow_both_sites(staging_stores):
    _intake, checkpoint = staging_stores
    envelope = json.loads(
        Path("fixtures/medical/fhir/staging_rehearsal/demo07_original.envelope.json").read_text(encoding="utf-8")
    )
    envelope["bundle"]["entry"] = [
        e
        for e in envelope["bundle"]["entry"]
        if (e.get("resource") or {}).get("resourceType") in {"Patient", "Observation"}
    ]
    for fixture_fn in (_hospital_01, _hospital_02):
        cfg, fixture = fixture_fn()
        pre = run_staging_preflight(config=cfg, fixture_service=fixture, checkpoint_store=checkpoint)
        if cfg["pilot"]["site_id"] == "site-synthetic-hospital-01":
            assert pre.status == "passed"
        else:
            assert pre.status == "passed"
        out = run_overlap_observation_workflow(envelope=envelope, fixture_service=fixture, preflight=pre)
        assert out["status"] == "ok"
