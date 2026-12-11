"""MEDX workflow HTTP routes with server-derived workflow principals."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.api.server import app
from src.medical.pet import service as pet_service
from src.medical.workflow import findings_service as workflow_service
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.dependencies import get_medx_workflow_principal, override_workflow_principal
from src.medical.workflow.principal import MedxWorkflowPrincipal


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    db = tmp_path / "api.db"
    monkeypatch.setenv("S3M_MEDX_PROFILE_DB", str(db))
    monkeypatch.setenv("S3M_MEDX_WORKFLOW_ENABLED", "true")
    pet_service.get_profile_store.cache_clear()
    pet_service.get_patient_evidence_service.cache_clear()
    workflow_service.get_findings_workflow_service.cache_clear()
    return TestClient(app)


_PRINCIPAL = MedxWorkflowPrincipal(
    actor_id="clinician-1",
    tenant_id="tenant-1",
    capabilities=frozenset(
        {MedxCapability.READ, MedxCapability.REVIEW, MedxCapability.ASSIGNMENT, MedxCapability.IMPORT}
    ),
    patient_grants=frozenset({"patient-1", "patient-2"}),
    source_grants=frozenset({"*"}),
    auth_source="test",
)


@pytest.fixture(autouse=True)
def workflow_principal() -> None:
    app.dependency_overrides[get_medx_workflow_principal] = override_workflow_principal(_PRINCIPAL)
    yield
    app.dependency_overrides.pop(get_medx_workflow_principal, None)


def test_workflow_seed_list_detail_review_on_shared_server_forbidden(client: TestClient) -> None:
    seed = client.post("/api/medx/workflow/seed-demo", json={"patient_id": "patient-1"})
    assert seed.status_code == 404


def test_findings_list_detail_review(client: TestClient) -> None:
    from src.medical.workflow.findings_service import get_findings_workflow_service
    from src.medical.workflow.principal_adapter import to_pet_principal

    pet = to_pet_principal(_PRINCIPAL)
    seeded = get_findings_workflow_service().seed_demo(pet, patient_id="patient-1")
    finding_id = seeded["finding"]["finding_id"]
    listed = client.get("/api/medx/workflow/findings", params={"patient_id": "patient-1"})
    assert listed.status_code == 200
    assert any(row["finding_id"] == finding_id for row in listed.json())
    detail = client.get(f"/api/medx/workflow/findings/{finding_id}")
    assert detail.status_code == 200
    body = detail.json()
    assert body["finding_kind"] == "report_derived_candidate"
    rev_id = body["revision_id"]
    review = client.post(
        f"/api/medx/workflow/findings/{finding_id}/reviews",
        json={"expected_revision_id": rev_id, "decision": "accepted"},
    )
    assert review.status_code == 200


def test_out_of_scope_patient_denied(client: TestClient) -> None:
    resp = client.get("/api/medx/workflow/findings", params={"patient_id": "patient-other"})
    assert resp.status_code == 403
