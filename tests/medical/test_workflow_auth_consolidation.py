"""Authorization consolidation — shared server vs isolated demo, two tenants."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.api.server import app
from src.medical.pet import service as pet_service
from src.medical.workflow import findings_service as workflow_service
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.dependencies import (
    FIXTURE_ACTOR_HEADER,
    FIXTURE_TOKEN_HEADER,
    get_medx_workflow_principal,
    override_workflow_principal,
)
from src.medical.workflow.demo_app import create_medx_demo_app
from src.medical.workflow.fixture_registry import MEDX_FIXTURE_DEMO_TOKEN
from src.medical.workflow.principal import MedxWorkflowPrincipal

_TENANT_A_CLIN = MedxWorkflowPrincipal(
    actor_id="clin-tenant-a",
    tenant_id="tenant-alpha",
    capabilities=frozenset(
        {MedxCapability.READ, MedxCapability.REVIEW, MedxCapability.ASSIGNMENT, MedxCapability.IMPORT}
    ),
    patient_grants=frozenset({"patient-alpha"}),
    source_grants=frozenset({"synthea"}),
    auth_source="test",
)

_TENANT_B_CLIN = MedxWorkflowPrincipal(
    actor_id="clin-tenant-b",
    tenant_id="tenant-beta",
    capabilities=frozenset({MedxCapability.READ, MedxCapability.REVIEW, MedxCapability.IMPORT}),
    patient_grants=frozenset({"patient-beta"}),
    source_grants=frozenset({"monai"}),
    auth_source="test",
)


@pytest.fixture()
def shared_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    db = tmp_path / "profile.db"
    monkeypatch.setenv("S3M_MEDX_PROFILE_DB", str(db))
    monkeypatch.setenv("S3M_MEDX_WORKFLOW_ENABLED", "true")
    pet_service.get_profile_store.cache_clear()
    pet_service.get_patient_evidence_service.cache_clear()
    workflow_service.get_findings_workflow_service.cache_clear()
    return TestClient(app)


@pytest.fixture()
def demo_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    db = tmp_path / "profile.db"
    monkeypatch.setenv("S3M_MEDX_PROFILE_DB", str(db))
    monkeypatch.setenv("S3M_MEDX_WORKFLOW_ENABLED", "true")
    pet_service.get_profile_store.cache_clear()
    pet_service.get_patient_evidence_service.cache_clear()
    workflow_service.get_findings_workflow_service.cache_clear()
    return TestClient(create_medx_demo_app())


def test_workflow_default_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("S3M_MEDX_WORKFLOW_ENABLED", raising=False)
    client = TestClient(app)
    assert client.get("/api/medx/workflow/status").status_code == 503


def test_unauthenticated_denied(shared_client: TestClient) -> None:
    assert shared_client.get("/api/medx/workflow/status").status_code == 401


def test_tenant_patient_and_source_grants(shared_client: TestClient) -> None:
    app.dependency_overrides[get_medx_workflow_principal] = override_workflow_principal(_TENANT_A_CLIN)
    try:
        ok = shared_client.post("/api/medx/workflow/import/gate", params={"source_id": "synthea"})
        assert ok.status_code == 200
        deny_source = shared_client.post("/api/medx/workflow/import/gate", params={"source_id": "monai"})
        assert deny_source.status_code == 403
        deny_patient = shared_client.get(
            "/api/medx/workflow/findings",
            params={"patient_id": "patient-beta"},
        )
        assert deny_patient.status_code == 403
    finally:
        app.dependency_overrides.pop(get_medx_workflow_principal, None)


def test_caller_supplied_identity_rejected(shared_client: TestClient) -> None:
    app.dependency_overrides[get_medx_workflow_principal] = override_workflow_principal(_TENANT_A_CLIN)
    try:
        inbox = shared_client.get(
            "/api/medx/workflow/follow-up/inbox",
            params={"viewer_id": "other-clinician", "role": "clinician"},
        )
        assert inbox.status_code == 403
    finally:
        app.dependency_overrides.pop(get_medx_workflow_principal, None)


def test_fixture_seed_demo_two_tenants(demo_client: TestClient) -> None:
    headers_a = {
        FIXTURE_ACTOR_HEADER: "demo-import",
        FIXTURE_TOKEN_HEADER: MEDX_FIXTURE_DEMO_TOKEN,
    }
    seed_a = demo_client.post(
        "/api/medx/workflow/demo/seed-demo",
        json={"patient_id": "synthetic-73475cb40a56"},
        headers=headers_a,
    )
    assert seed_a.status_code == 200

    denied = demo_client.post(
        "/api/medx/workflow/demo/seed-demo",
        json={"patient_id": "synthetic-not-granted"},
        headers=headers_a,
    )
    assert denied.status_code == 403


def test_legacy_patient360_demo_unchanged() -> None:
    if os.environ.get("S3M_MEDX_API_ENABLED", "").lower() in {"0", "false", "no"}:
        pytest.skip("MEDX API explicitly disabled")
    client = TestClient(app)
    resp = client.get("/api/medx/patient360/demo", params={"seed": 42})
    assert resp.status_code == 200
