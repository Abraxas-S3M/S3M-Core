"""MEDX workflow entry — fail-closed auth and fixture demo isolation."""

from __future__ import annotations

import os
from typing import Generator

import pytest
from fastapi.testclient import TestClient

from src.api.server import app
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.dependencies import (
    FIXTURE_ACTOR_HEADER,
    FIXTURE_TOKEN_HEADER,
    get_medx_workflow_principal,
    override_workflow_principal,
)
from src.medical.workflow.fixture_registry import MEDX_FIXTURE_DEMO_TOKEN
from src.medical.workflow.principal import MedxWorkflowPrincipal

client = TestClient(app)

_CLINICIAN = MedxWorkflowPrincipal(
    actor_id="test-clinician",
    tenant_id="test-tenant",
    capabilities=frozenset(
        {MedxCapability.READ, MedxCapability.REVIEW, MedxCapability.ASSIGNMENT, MedxCapability.IMPORT}
    ),
    patient_grants=frozenset({"synthetic-*"}),
    source_grants=frozenset({"medplum", "monai"}),
    auth_source="test",
)

_READ_ONLY = MedxWorkflowPrincipal(
    actor_id="test-reader",
    tenant_id="test-tenant",
    capabilities=frozenset({MedxCapability.READ}),
    patient_grants=frozenset({"synthetic-73475cb40a56"}),
    source_grants=frozenset({"*"}),
    auth_source="test",
)


@pytest.fixture
def workflow_enabled(monkeypatch: pytest.MonkeyPatch) -> Generator[None, None, None]:
    monkeypatch.setenv("S3M_MEDX_WORKFLOW_ENABLED", "true")
    yield


@pytest.fixture
def workflow_disabled(monkeypatch: pytest.MonkeyPatch) -> Generator[None, None, None]:
    monkeypatch.setenv("S3M_MEDX_WORKFLOW_ENABLED", "false")
    yield


def test_workflow_routes_fail_closed_when_disabled(workflow_disabled: None) -> None:
    resp = client.get("/api/medx/workflow/status")
    assert resp.status_code == 503


def test_workflow_requires_principal_when_enabled(workflow_enabled: None) -> None:
    resp = client.get("/api/medx/workflow/status")
    assert resp.status_code == 401


def test_workflow_status_with_dependency_override(workflow_enabled: None) -> None:
    app.dependency_overrides[get_medx_workflow_principal] = override_workflow_principal(_CLINICIAN)
    try:
        resp = client.get("/api/medx/workflow/status")
        assert resp.status_code == 200
        body = resp.json()
        assert body["capabilities"]["read"] is True
        assert body["principal"]["tenant_id"] == "test-tenant"
    finally:
        app.dependency_overrides.pop(get_medx_workflow_principal, None)


def test_fixture_demo_routes_not_on_shared_server(workflow_enabled: None) -> None:
    headers = {
        FIXTURE_ACTOR_HEADER: "demo-clinician",
        FIXTURE_TOKEN_HEADER: MEDX_FIXTURE_DEMO_TOKEN,
    }
    resp = client.get("/api/medx/workflow/demo/patient360", params={"seed": 42}, headers=headers)
    assert resp.status_code == 404


def test_fixture_demo_patient360_on_isolated_app(workflow_enabled: None) -> None:
    from src.medical.workflow.demo_app import create_medx_demo_app

    demo_client = TestClient(create_medx_demo_app())
    headers = {
        FIXTURE_ACTOR_HEADER: "demo-clinician",
        FIXTURE_TOKEN_HEADER: MEDX_FIXTURE_DEMO_TOKEN,
    }
    resp = demo_client.get("/api/medx/workflow/demo/patient360", params={"seed": 42}, headers=headers)
    assert resp.status_code == 200
    assert "SYNTHETIC" in resp.json()["synthetic_label"]


def test_fixture_headers_rejected_on_jwt_route(workflow_enabled: None) -> None:
    headers = {
        FIXTURE_ACTOR_HEADER: "demo-clinician",
        FIXTURE_TOKEN_HEADER: MEDX_FIXTURE_DEMO_TOKEN,
    }
    resp = client.post("/api/medx/workflow/patient360", json={"seed": 42}, headers=headers)
    assert resp.status_code == 401


def test_request_role_does_not_broaden_capabilities(workflow_enabled: None) -> None:
    app.dependency_overrides[get_medx_workflow_principal] = override_workflow_principal(_READ_ONLY)
    try:
        denied = client.post(
            "/api/medx/workflow/patient360",
            json={"seed": 7, "role": "clinician", "tenant_id": "evil", "patient_id": "synthetic-fake"},
        )
        assert denied.status_code == 403

        allowed = client.post("/api/medx/workflow/patient360", json={"seed": 42, "role": "admin"})
        assert allowed.status_code == 200
    finally:
        app.dependency_overrides.pop(get_medx_workflow_principal, None)


def test_import_gate_respects_source_grants(workflow_enabled: None) -> None:
    app.dependency_overrides[get_medx_workflow_principal] = override_workflow_principal(_CLINICIAN)
    try:
        ok = client.post("/api/medx/workflow/import/gate", params={"source_id": "monai"})
        assert ok.status_code == 200
        assert ok.json()["staged"] is True
        deny = client.post("/api/medx/workflow/import/gate", params={"source_id": "boltz"})
        assert deny.status_code == 403
    finally:
        app.dependency_overrides.pop(get_medx_workflow_principal, None)


def test_legacy_patient360_demo_unchanged() -> None:
    if os.environ.get("S3M_MEDX_API_ENABLED", "").lower() in {"0", "false", "no"}:
        pytest.skip("MEDX API explicitly disabled")
    resp = client.get("/api/medx/patient360/demo", params={"seed": 42})
    assert resp.status_code == 200
