"""MX-55 — JSON-schema contract tests for console APIs."""

from __future__ import annotations

from pathlib import Path

import jsonschema
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.medical_audit_routes import router as audit_router
from src.api.medical_compliance_routes import router as compliance_router
from src.api.medical_patients_routes import patients_router
from src.api.medical_system_routes import router as system_router
from src.medical import platform_hooks
from src.medical.compliance.api_service import reset_compliance_pack_index_for_tests
from src.medical.platform_audit.query import reset_platform_audit_query_cache
from src.medical.workflow.dependencies import FIXTURE_ACTOR_HEADER, FIXTURE_TOKEN_HEADER
from src.medical.workflow.fixture_registry import MEDX_FIXTURE_DEMO_TOKEN
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.principal import MedxWorkflowPrincipal
from src.medical.identity.dependencies import get_medx_principal_with_fixture

AUDIT_EVENTS_SCHEMA = {
    "type": "object",
    "required": ["items", "next_cursor", "chain"],
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "required": [
                    "seq",
                    "recorded_at",
                    "domain",
                    "event",
                    "summary",
                    "entry_hash",
                    "prev_hash",
                ],
                "properties": {
                    "actor_id": {"type": ["string", "null"]},
                    "patient_ref": {"type": ["string", "null"]},
                },
            },
        },
        "next_cursor": {"type": ["string", "null"]},
        "chain": {
            "type": "object",
            "required": ["verified", "verified_through_seq", "break_at_seq"],
        },
    },
}

COMPLIANCE_EVIDENCE_SCHEMA = {
    "type": "object",
    "required": ["generated_at", "items", "packs"],
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["control_id", "framework", "title", "status", "evidence"],
                "properties": {
                    "status": {
                        "enum": ["collected", "in_progress", "missing", "not_applicable"]
                    },
                    "updated_at": {"type": ["string", "null"]},
                },
            },
        },
        "packs": {"type": "array"},
    },
}

SYSTEM_STATUS_SCHEMA = {
    "type": "object",
    "required": [
        "deployment_profile",
        "synthetic_only",
        "inference",
        "knowledge_live",
        "denylisted_providers",
        "media_provider",
        "build",
        "checked_at",
    ],
    "properties": {
        "synthetic_only": {"const": True},
        "media_provider": {"enum": ["fake", "livekit"]},
        "inference": {
            "type": "object",
            "required": ["execution_enabled", "medx_inference_enabled"],
        },
        "build": {
            "type": "object",
            "required": ["version", "commit"],
        },
    },
}

PATIENT_SEARCH_SCHEMA = {
    "type": "object",
    "required": ["synthetic", "items"],
    "properties": {
        "synthetic": {"const": True},
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["patient_id", "display_name", "age", "sex", "mrn"],
            },
        },
    },
}


@pytest.fixture()
def contract_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    audit_db = tmp_path / "audit.db"
    monkeypatch.setenv("S3M_MEDX_PLATFORM_AUDIT_DB", str(audit_db))
    monkeypatch.setenv("S3M_MEDX_COMPLIANCE_PACKS_DIR", str(tmp_path / "packs"))
    monkeypatch.setenv("S3M_MEDX_WORKFLOW_ENABLED", "true")
    monkeypatch.setenv("S3M_MEDX_API_ENABLED", "true")
    monkeypatch.setenv("S3M_MEDX_FIXTURE_AUTH", "true")
    reset_platform_audit_query_cache()
    platform_hooks.append_audit("console", "contract_seed", {"actor_id": "tester"})
    reset_compliance_pack_index_for_tests()
    mini = FastAPI()
    mini.include_router(audit_router)
    mini.include_router(compliance_router)
    mini.include_router(system_router)
    mini.include_router(patients_router, prefix="/api/medx")
    principal = MedxWorkflowPrincipal(
        actor_id="demo-clinician",
        tenant_id="synthetic-tenant-a",
        capabilities=frozenset({MedxCapability.READ, MedxCapability.PATIENT_READ, MedxCapability.AUDIT_READ, MedxCapability.COMPLIANCE}),
        patient_grants=frozenset({"*"}),
        source_grants=frozenset({"*"}),
        auth_source="test",
    )
    mini.dependency_overrides[get_medx_principal_with_fixture] = lambda: principal
    return TestClient(mini)


def test_console_contracts(contract_client: TestClient) -> None:
    headers = {FIXTURE_ACTOR_HEADER: "compliance-officer", FIXTURE_TOKEN_HEADER: MEDX_FIXTURE_DEMO_TOKEN}
    audit = contract_client.get("/api/medical/audit/events", headers=headers)
    assert audit.status_code == 200
    jsonschema.validate(audit.json(), AUDIT_EVENTS_SCHEMA)

    evidence = contract_client.get("/api/medical/compliance/evidence", headers=headers)
    assert evidence.status_code == 200
    jsonschema.validate(evidence.json(), COMPLIANCE_EVIDENCE_SCHEMA)

    status = contract_client.get("/api/medical/system/status")
    assert status.status_code == 200
    jsonschema.validate(status.json(), SYSTEM_STATUS_SCHEMA)

    patients = contract_client.get("/api/medx/patients", params={"query": "0048213"})
    assert patients.status_code == 200
    jsonschema.validate(patients.json(), PATIENT_SEARCH_SCHEMA)
