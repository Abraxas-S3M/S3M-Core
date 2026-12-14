"""MX-55 — console API behavior tests."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.medical_audit_routes import router as audit_router
from src.api.medical_compliance_routes import router as compliance_router
from src.api.medical_patients_routes import patients_router
from src.api.medical_system_routes import router as system_router
from src.medical import platform_hooks
from src.medical.compliance.api_service import reset_compliance_pack_index_for_tests
from src.medical.platform_audit.query import PlatformAuditQueryService, reset_platform_audit_query_cache
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.dependencies import FIXTURE_ACTOR_HEADER, FIXTURE_TOKEN_HEADER
from src.medical.workflow.fixture_registry import MEDX_FIXTURE_DEMO_TOKEN
from src.medical.workflow.principal import MedxWorkflowPrincipal


@pytest.fixture()
def audit_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    audit_db = tmp_path / "audit_chain.db"
    monkeypatch.setenv("S3M_MEDX_PLATFORM_AUDIT_DB", str(audit_db))
    monkeypatch.setenv("S3M_MEDX_WORKFLOW_ENABLED", "true")
    monkeypatch.setenv("S3M_MEDX_FIXTURE_AUTH", "true")
    reset_platform_audit_query_cache()
    platform_hooks.clear_pending_notifications()
    yield audit_db


@pytest.fixture()
def console_client(audit_db: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("S3M_MEDX_COMPLIANCE_PACKS_DIR", str(tmp_path / "packs"))
    monkeypatch.setenv("S3M_MEDX_API_ENABLED", "true")
    reset_compliance_pack_index_for_tests()
    mini = FastAPI()
    mini.include_router(audit_router)
    mini.include_router(compliance_router)
    mini.include_router(system_router)
    mini.include_router(patients_router, prefix="/api/medx")
    yield TestClient(mini)
    reset_compliance_pack_index_for_tests()


def _fixture_headers(actor: str) -> dict[str, str]:
    return {FIXTURE_ACTOR_HEADER: actor, FIXTURE_TOKEN_HEADER: MEDX_FIXTURE_DEMO_TOKEN}


def test_audit_query_scrubbed_and_audited(console_client: TestClient, audit_db: Path) -> None:
    platform_hooks.append_audit(
        "telehealth",
        "note_signed_off",
        {"actor_id": "clin-1", "patient_ref": "patient-wl-001", "free_text_note": "SECRET"},
    )
    resp = console_client.get("/api/medical/audit/events", headers=_fixture_headers("compliance-officer"))
    assert resp.status_code == 200
    body = resp.json()
    assert body["chain"]["verified"] is True
    assert len(body["items"]) >= 1
    item = next(row for row in body["items"] if row["event"] == "note_signed_off")
    assert "free_text_note" not in item["summary"]
    assert "SECRET" not in item["summary"]
    assert "payload_json" not in item

    conn = sqlite3.connect(audit_db)
    rows = conn.execute(
        "SELECT event FROM platform_audit WHERE domain='audit' AND event='events_queried'"
    ).fetchall()
    conn.close()
    assert rows


def test_audit_capability_enforced(console_client: TestClient) -> None:
    resp = console_client.get("/api/medical/audit/events", headers=_fixture_headers("demo-import"))
    assert resp.status_code == 403


def test_audit_chain_break_reported(audit_db: Path) -> None:
    platform_hooks.append_audit("genomics", "open_panel", {"case": "syn-1"})
    platform_hooks.append_audit("genomics", "close_panel", {"case": "syn-1"})
    conn = sqlite3.connect(audit_db)
    conn.execute("UPDATE platform_audit SET entry_hash = ? WHERE seq = 1", ("f" * 64,))
    conn.commit()
    conn.close()
    svc = PlatformAuditQueryService(str(audit_db))
    status = svc.verify_chain()
    assert status.verified is False
    assert status.break_at_seq == 1


def test_compliance_evidence_list(console_client: TestClient) -> None:
    from src.medical.compliance.loader import load_compliance_controls

    doc = load_compliance_controls()
    resp = console_client.get("/api/medical/compliance/evidence", headers=_fixture_headers("compliance-officer"))
    assert resp.status_code == 200
    body = resp.json()
    assert len(body["items"]) == len(doc.get("controls") or [])


def test_compliance_pack_build_and_download(console_client: TestClient) -> None:
    created = console_client.post(
        "/api/medical/compliance/evidence/packs",
        json={"framework": "HIPAA"},
        headers=_fixture_headers("compliance-officer"),
    )
    assert created.status_code == 202
    pack_id = created.json()["pack_id"]
    download = console_client.get(
        f"/api/medical/compliance/evidence/packs/{pack_id}/download",
        headers=_fixture_headers("compliance-officer"),
    )
    assert download.status_code == 200
    assert download.headers["content-type"].startswith("application/zip")


def test_system_status_reflects_flags(console_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("S3M_MEDX_KNOWLEDGE_LIVE", "1")
    monkeypatch.setenv("S3M_MEDX_BUILD_VERSION", "mx55-test")
    monkeypatch.setenv("S3M_GIT_COMMIT", "abc123")
    console_client.app.dependency_overrides.clear()
    principal = MedxWorkflowPrincipal(
        actor_id="viewer",
        tenant_id="synthetic-tenant-a",
        capabilities=frozenset({MedxCapability.READ}),
        patient_grants=frozenset({"*"}),
        source_grants=frozenset({"*"}),
        auth_source="test",
    )
    from src.medical.identity.dependencies import get_medx_principal_with_fixture

    console_client.app.dependency_overrides[get_medx_principal_with_fixture] = lambda: principal
    resp = console_client.get("/api/medical/system/status")
    assert resp.status_code == 200
    body = resp.json()
    assert body["knowledge_live"] is True
    assert body["build"]["version"] == "mx55-test"
    assert body["inference"]["execution_enabled"] is False


def test_patient_search_tenant_and_capability(console_client: TestClient) -> None:
    ok = console_client.get(
        "/api/medx/patients",
        params={"query": "Amina"},
        headers=_fixture_headers("demo-clinician"),
    )
    assert ok.status_code == 200
    items = ok.json()["items"]
    assert items and items[0]["patient_id"] == "patient-wl-001"

    denied = console_client.get(
        "/api/medx/patients",
        params={"query": "Amina"},
        headers=_fixture_headers("synthetic-patient-demo"),
    )
    assert denied.status_code == 403

    # Tenant-b principal with patient_read should not see tenant-a worklist patients.
    mini_principal = MedxWorkflowPrincipal(
        actor_id="demo-import",
        tenant_id="synthetic-tenant-b",
        capabilities=frozenset({MedxCapability.PATIENT_READ}),
        patient_grants=frozenset({"*"}),
        source_grants=frozenset({"*"}),
        auth_source="test",
    )
    from src.medical.identity.dependencies import get_medx_principal_with_fixture

    console_client.app.dependency_overrides[get_medx_principal_with_fixture] = lambda: mini_principal
    empty = console_client.get("/api/medx/patients", params={"query": "Amina"})
    assert empty.status_code == 200
    assert empty.json()["items"] == []
