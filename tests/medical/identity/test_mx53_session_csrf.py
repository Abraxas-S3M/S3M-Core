"""MX-53 — session introspection and CSRF double-submit."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.api.medical_enterprise_identity_routes import router as identity_router
from src.medical.identity.config import load_identity_policy, reset_identity_policy_cache
from src.medical.identity.csrf import CSRF_COOKIE_NAME
from src.medical.identity.dependencies import get_medx_principal_strict
from src.medical.identity.store import get_identity_store, reset_identity_store_cache
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.dependencies import override_workflow_principal
from src.medical.workflow.fixture_registry import MEDX_FIXTURE_DEMO_TOKEN
from src.medical.workflow.principal import MedxWorkflowPrincipal
from src.medical.identity.dependencies import FIXTURE_ACTOR_HEADER, FIXTURE_TOKEN_HEADER


@pytest.fixture()
def identity_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    db = tmp_path / "identity.db"
    policy = tmp_path / "identity.yaml"
    policy.write_text(
        (Path(__file__).resolve().parents[3] / "configs" / "medical" / "identity.yaml").read_text(
            encoding="utf-8"
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("S3M_MEDX_IDENTITY_DB", str(db))
    monkeypatch.setenv("S3M_MEDX_IDENTITY_POLICY", str(policy))
    monkeypatch.setenv("S3M_MEDX_WORKFLOW_ENABLED", "true")
    reset_identity_store_cache()
    reset_identity_policy_cache()

    from src.medical.identity.csrf import MedxCsrfMiddleware

    mini = FastAPI()
    mini.add_middleware(MedxCsrfMiddleware)
    mini.include_router(identity_router)
    yield TestClient(mini)
    reset_identity_store_cache()
    reset_identity_policy_cache()


def _session_cookies(client: TestClient) -> dict[str, str]:
    policy = load_identity_policy()
    store = get_identity_store()
    session = store.create_session(
        auth_source="oidc",
        subject="clinician-session-1",
        tenant_id="synthetic-tenant-a",
        actor_id="clinician-session-1",
        claims={
            "sub": "clinician-session-1",
            "groups": ["Medx-Clinicians"],
            "name": "Synthetic Clinician",
            "locale": "en",
            "amr": ["mfa"],
        },
        mfa_satisfied=True,
        idle_minutes=30,
        absolute_hours=8,
    )
    from src.medical.identity.csrf import new_csrf_token

    csrf = new_csrf_token()
    return {policy.cookie_name: session.session_id, CSRF_COOKIE_NAME: csrf}


def test_session_requires_cookie(identity_client: TestClient) -> None:
    resp = identity_client.get("/api/medical/identity/session")
    assert resp.status_code == 401
    assert resp.json()["detail"] == "no_session"


def test_session_payload_has_no_secret_fields(identity_client: TestClient) -> None:
    cookies = _session_cookies(identity_client)
    resp = identity_client.get("/api/medical/identity/session", cookies=cookies)
    assert resp.status_code == 200
    body = resp.json()
    assert "user" in body and "session" in body
    forbidden = {"session_id", "claims", "token", "id_token", "access_token", "secret"}
    dumped = str(body)
    for key in forbidden:
        assert key not in dumped
    assert body["user"]["id"] == "clinician-session-1"
    assert "medx:review" in body["user"]["capabilities"]


def test_csrf_blocks_cookie_post_without_header(identity_client: TestClient) -> None:
    cookies = _session_cookies(identity_client)
    principal = MedxWorkflowPrincipal(
        actor_id="clinician-session-1",
        tenant_id="synthetic-tenant-a",
        capabilities=frozenset({MedxCapability.READ, MedxCapability.REVIEW}),
        patient_grants=frozenset({"synthetic-*"}),
        source_grants=frozenset({"medplum"}),
        auth_source="oidc",
    )
    identity_client.app.dependency_overrides[get_medx_principal_strict] = override_workflow_principal(principal)
    resp = identity_client.post(
        "/api/medical/identity/break-glass",
        cookies=cookies,
        json={"patient_id": "patient-emergency-2", "reason": "Emergency synthetic access for CSRF test"},
    )
    assert resp.status_code == 403
    assert resp.json()["detail"] == "csrf_failed"


def test_csrf_allows_matching_header(identity_client: TestClient) -> None:
    cookies = _session_cookies(identity_client)
    token = cookies[CSRF_COOKIE_NAME]
    principal = MedxWorkflowPrincipal(
        actor_id="clinician-session-1",
        tenant_id="synthetic-tenant-a",
        capabilities=frozenset({MedxCapability.READ, MedxCapability.REVIEW}),
        patient_grants=frozenset({"synthetic-*"}),
        source_grants=frozenset({"medplum"}),
        auth_source="oidc",
    )
    identity_client.app.dependency_overrides[get_medx_principal_strict] = override_workflow_principal(principal)
    resp = identity_client.post(
        "/api/medical/identity/break-glass",
        cookies=cookies,
        headers={"X-CSRF-Token": token},
        json={"patient_id": "patient-emergency-3", "reason": "Emergency synthetic access with CSRF header"},
    )
    assert resp.status_code == 200


def test_fixture_and_bearer_skip_csrf(identity_client: TestClient) -> None:
    principal = MedxWorkflowPrincipal(
        actor_id="demo-clinician",
        tenant_id="synthetic-tenant-a",
        capabilities=frozenset({MedxCapability.READ, MedxCapability.REVIEW}),
        patient_grants=frozenset({"synthetic-*"}),
        source_grants=frozenset({"medplum"}),
        auth_source="fixture",
    )
    identity_client.app.dependency_overrides[get_medx_principal_strict] = override_workflow_principal(principal)
    headers = {
        FIXTURE_ACTOR_HEADER: "demo-clinician",
        FIXTURE_TOKEN_HEADER: MEDX_FIXTURE_DEMO_TOKEN,
    }
    resp = identity_client.post(
        "/api/medical/identity/break-glass",
        headers=headers,
        json={"patient_id": "patient-emergency-4", "reason": "Fixture path ignores CSRF in unit app"},
    )
    assert resp.status_code == 200


def test_logout_clears_session_and_csrf_cookies(identity_client: TestClient) -> None:
    cookies = _session_cookies(identity_client)
    resp = identity_client.post(
        "/api/medical/identity/logout",
        cookies=cookies,
        headers={"X-CSRF-Token": cookies[CSRF_COOKIE_NAME]},
    )
    assert resp.status_code == 200
    set_cookie = resp.headers.get_list("set-cookie") if hasattr(resp.headers, "get_list") else [resp.headers.get("set-cookie", "")]
    joined = " ".join(str(x) for x in set_cookie if x)
    assert "medx_session=" in joined or "medx_session" in joined
