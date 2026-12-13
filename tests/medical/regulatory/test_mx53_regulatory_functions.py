"""MX-53 regulatory function listing for clinical-mode UI."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

import src.api.medical_interactions_routes  # noqa: F401 — populate regulatory registry

from src.api.medical_regulatory_routes import router as regulatory_router
from src.medical.identity.dependencies import get_medx_principal_strict
from src.medical.regulatory.boundary import list_registered_regulatory_functions
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.dependencies import override_workflow_principal
from src.medical.workflow.principal import MedxWorkflowPrincipal


def test_regulatory_functions_lists_registry() -> None:
    assert list(list_registered_regulatory_functions()), "expected MX-16+ regulatory registrations"

    principal = MedxWorkflowPrincipal(
        actor_id="reader-1",
        tenant_id="synthetic-tenant-a",
        capabilities=frozenset({MedxCapability.READ}),
        patient_grants=frozenset(),
        source_grants=frozenset(),
        auth_source="test",
    )
    mini = FastAPI()
    mini.include_router(regulatory_router)
    mini.dependency_overrides[get_medx_principal_strict] = override_workflow_principal(principal)
    client = TestClient(mini)
    resp = client.get("/api/medical/regulatory/functions")
    assert resp.status_code == 200
    items = resp.json()["functions"]
    assert items
    sample = items[0]
    assert set(sample) == {
        "function",
        "module",
        "audience",
        "regulatory_class",
        "device_candidate_allowed",
    }
