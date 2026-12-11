"""MEDX model gateway routing, fallback, dual-run disagreement, and admin API authz."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.api.server import app
from src.medical.model_gateway.executor import MedxModelGatewayExecutor
from src.medical.model_gateway.routing_models import GatewayRouteContext, GatewayRequestStatus
from src.medical.model_gateway.provider_registry import clear_model_provider_registry
from src.medical.model_gateway.routing_table import load_task_routing_spec, provider_eval_score
from src.medical.handoff.arbitration_service import EvidenceArbitrationService
from src.medical.model_gateway.service import MedxModelGatewayService, clear_medx_model_gateway_service_cache
from src.medical.persistence.store import MedxPersistenceStore, clear_medx_store_singleton
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.dependencies import get_medx_workflow_principal, override_workflow_principal
from src.medical.workflow.principal import MedxWorkflowPrincipal


@pytest.fixture
def medx_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    db = tmp_path / "medx_gateway.db"
    monkeypatch.setenv("MEDX_DB_PATH", str(db))
    monkeypatch.setenv("S3M_MEDX_API_ENABLED", "true")
    monkeypatch.setenv("S3M_MEDX_WORKFLOW_ENABLED", "true")
    clear_medx_store_singleton()
    clear_model_provider_registry()
    clear_medx_model_gateway_service_cache()
    yield db
    clear_medx_store_singleton()
    clear_model_provider_registry()
    clear_medx_model_gateway_service_cache()


@pytest.fixture
def gateway_svc(medx_db: Path) -> MedxModelGatewayService:
    store = MedxPersistenceStore(medx_db)
    executor = MedxModelGatewayExecutor()
    return MedxModelGatewayService(
        store=store,
        executor=executor,
        arbitration=EvidenceArbitrationService(store=store),
    )


_ADMIN = MedxWorkflowPrincipal(
    actor_id="gw-admin",
    tenant_id="synthetic-tenant-a",
    capabilities=frozenset({MedxCapability.READ, MedxCapability.POLICY_ADMIN}),
    patient_grants=frozenset({"synthetic-*"}),
    source_grants=frozenset({"*"}),
    auth_source="test",
)

_CLINICIAN = MedxWorkflowPrincipal(
    actor_id="gw-clin",
    tenant_id="synthetic-tenant-a",
    capabilities=frozenset({MedxCapability.READ, MedxCapability.REVIEW}),
    patient_grants=frozenset({"synthetic-*"}),
    source_grants=frozenset({"*"}),
    auth_source="test",
)


def test_routing_table_resolution_for_known_task() -> None:
    spec = load_task_routing_spec("summarize_amended_report")
    assert spec is not None
    assert len(spec.candidates) >= 2
    assert spec.candidates[0].provider_id == "s3m.medgemma_2_e4b"
    assert provider_eval_score("s3m.det.summarize_amended_report") >= 0.88


def test_budget_driven_fallback_skips_over_budget_primary(gateway_svc: MedxModelGatewayService) -> None:
    gateway_svc._executor.set_cost_profile("s3m.medgemma_2_e4b", cost_usd=0.99, latency_ms=1000)
    ctx = GatewayRouteContext(
        tenant_id="synthetic-tenant-a",
        task_id="summarize_amended_report",
        data_class="SYNTHETIC",
        patient_id="patient-syn-radiology-06",
        request_id="gw-req-budget-fallback",
    )
    out = gateway_svc.route_request(ctx)
    assert out["status"] in {
        GatewayRequestStatus.COMPLETED.value,
        GatewayRequestStatus.FALLBACK_USED.value,
    }
    assert out["decision"]["selected_provider_id"] == "s3m.det.summarize_amended_report"
    excluded = out["decision"]["resolution"]["excluded"]
    assert any(
        row.get("provider_id") == "s3m.medgemma_2_e4b" and "cost_estimate_exceeds_max" in row.get("reasons", [])
        for row in excluded
    )


def test_dual_run_disagreement_surfaces_both_outputs(gateway_svc: MedxModelGatewayService) -> None:
    ctx = GatewayRouteContext(
        tenant_id="synthetic-tenant-a",
        task_id="summarize_amended_report_dual_probe",
        data_class="SYNTHETIC",
        patient_id="patient-syn-radiology-06",
        request_id="gw-req-dual-disagree",
        checkpoint="cp-gateway-dual",
    )
    out = gateway_svc.route_request(ctx)
    assert out["status"] == GatewayRequestStatus.DISAGREEMENT_CLINICIAN_ADJUDICATION_REQUIRED.value
    response = out["response"]
    assert response is not None
    assert response["merged"] is False
    assert response["auto_merge"] is False
    assert response["status_label"] == "disagreement — clinician adjudication required"
    assert len(response["outputs"]) == 2
    assert response["arbitration"]["substantive_disagreements"]
    provider_ids = {block["provider_id"] for block in response["outputs"]}
    assert "s3m.medgemma_2_e4b" in provider_ids
    assert "external.fixture_shadow_summarizer" in provider_ids


@pytest.fixture()
def api_client(medx_db: Path) -> TestClient:
    return TestClient(app)


def test_gateway_providers_route_requires_admin(api_client: TestClient) -> None:
    app.dependency_overrides[get_medx_workflow_principal] = override_workflow_principal(_CLINICIAN)
    try:
        denied = api_client.get("/medx/v1/model-gateway/providers")
        assert denied.status_code == 403
        app.dependency_overrides[get_medx_workflow_principal] = override_workflow_principal(_ADMIN)
        ok = api_client.get("/medx/v1/model-gateway/providers")
        assert ok.status_code == 200
        body = ok.json()
        assert body["tenant_id"] == "synthetic-tenant-a"
        assert any(p["provider_id"] == "s3m.medgemma_2_e4b" for p in body["providers"])
    finally:
        app.dependency_overrides.pop(get_medx_workflow_principal, None)


def test_gateway_decision_audit_route_admin_only(
    gateway_svc: MedxModelGatewayService, api_client: TestClient
) -> None:
    ctx = GatewayRouteContext(
        tenant_id="synthetic-tenant-a",
        task_id="summarize_amended_report",
        data_class="SYNTHETIC",
        patient_id="patient-syn-radiology-06",
        request_id="gw-req-audit-trail",
    )
    gateway_svc.route_request(ctx)

    app.dependency_overrides[get_medx_workflow_principal] = override_workflow_principal(_CLINICIAN)
    denied = api_client.get("/medx/v1/model-gateway/decisions/gw-req-audit-trail")
    assert denied.status_code == 403

    app.dependency_overrides[get_medx_workflow_principal] = override_workflow_principal(_ADMIN)
    ok = api_client.get("/medx/v1/model-gateway/decisions/gw-req-audit-trail")
    assert ok.status_code == 200
    audit = ok.json()
    assert audit["request_id"] == "gw-req-audit-trail"
    assert audit["decision"]["selected_provider_id"]

    app.dependency_overrides.pop(get_medx_workflow_principal, None)
