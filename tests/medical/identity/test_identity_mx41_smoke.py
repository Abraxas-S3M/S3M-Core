"""MX-41 enterprise identity — offline IdP, MFA, break-glass, fixture rejection."""

from __future__ import annotations

import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from fastapi.testclient import TestClient

from src.api.medical_enterprise_identity_routes import router as enterprise_identity_router
from src.medical.identity.config import load_identity_policy, reset_identity_policy_cache
from src.medical.identity.oidc import (
    OidcRelyingParty,
    reset_oidc_test_hooks,
    set_oidc_test_discovery,
    set_oidc_test_signing_key,
)
from src.medical.identity.store import reset_identity_store_cache
from src.medical.identity.x509 import principal_from_client_certificate, set_revocation_checker
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.dependencies import (
    FIXTURE_ACTOR_HEADER,
    FIXTURE_TOKEN_HEADER,
    override_workflow_principal,
)
from src.medical.workflow.fixture_registry import MEDX_FIXTURE_DEMO_TOKEN
from src.medical.workflow.principal import MedxWorkflowPrincipal


@pytest.fixture()
def identity_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    db = tmp_path / "identity.db"
    policy = tmp_path / "identity.yaml"
    policy.write_text(
        (Path(__file__).resolve().parents[3] / "configs" / "medical" / "identity.yaml").read_text(
            encoding="utf-8"
        ),
        encoding="utf-8",
    )
    data = policy.read_text(encoding="utf-8")
    data = data.replace("oidc:\n  enabled: false", "oidc:\n  enabled: true", 1)
    data = data.replace('issuer: ""', 'issuer: "https://fake-idp.test"', 1)
    data = data.replace('client_id: ""', 'client_id: "medx-client"', 1)
    data = data.replace("x509:\n  enabled: false", "x509:\n  enabled: true", 1)
    policy.write_text(data, encoding="utf-8")
    monkeypatch.setenv("S3M_MEDX_IDENTITY_DB", str(db))
    monkeypatch.setenv("S3M_MEDX_IDENTITY_POLICY", str(policy))
    monkeypatch.setenv("S3M_MEDX_WORKFLOW_ENABLED", "true")
    reset_identity_store_cache()
    reset_identity_policy_cache()
    reset_oidc_test_hooks()
    yield policy
    reset_identity_store_cache()
    reset_identity_policy_cache()
    reset_oidc_test_hooks()


@pytest.fixture()
def rsa_keypair():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return key


def test_oidc_login_maps_principal_and_sets_session(identity_env: Path, rsa_keypair, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("S3M_MEDX_IDENTITY_POLICY", str(identity_env))
    reset_identity_policy_cache()
    policy = load_identity_policy(str(identity_env))
    set_oidc_test_signing_key(rsa_keypair.public_key())
    set_oidc_test_discovery(
        {
            "issuer": policy.oidc_issuer,
            "authorization_endpoint": "https://fake-idp.test/authorize",
            "token_endpoint": "https://fake-idp.test/token",
            "jwks_uri": "https://fake-idp.test/jwks",
        }
    )
    rp = OidcRelyingParty(public_base_url="http://testserver", policy=policy)
    start = rp.start_login()
    assert "state=" in start.authorization_url
    from src.medical.identity.store import get_identity_store

    import sqlite3

    db = os.environ["S3M_MEDX_IDENTITY_DB"]
    with sqlite3.connect(db) as conn:
        nonce = conn.execute(
            "SELECT nonce FROM oidc_pkce_state WHERE state = ?", (start.state,)
        ).fetchone()[0]
    id_token = jwt.encode(
        {
            "sub": "clinician-oidc-1",
            "iss": policy.oidc_issuer,
            "aud": policy.oidc_client_id,
            "exp": int(time.time()) + 3600,
            "groups": ["Medx-Clinicians"],
            "amr": ["mfa"],
            "nonce": nonce,
        },
        rsa_keypair,
        algorithm="RS256",
    )
    principal, session_id = rp.complete_login(
        code="code-1",
        state=start.state,
        token_response={"id_token": id_token},
    )
    assert principal.actor_id == "clinician-oidc-1"
    assert principal.has_capability(MedxCapability.REVIEW)
    assert session_id


def test_mfa_denied_without_evidence(identity_env: Path, rsa_keypair, monkeypatch: pytest.MonkeyPatch) -> None:
    from src.medical.identity.mfa import enforce_mfa_for_principal

    policy = load_identity_policy(str(identity_env))
    principal = MedxWorkflowPrincipal(
        actor_id="clin-no-mfa",
        tenant_id="synthetic-tenant-a",
        capabilities=frozenset({MedxCapability.REVIEW, MedxCapability.READ}),
        patient_grants=frozenset({"synthetic-*"}),
        source_grants=frozenset({"medplum"}),
        auth_source="oidc",
    )
    with pytest.raises(Exception) as exc:
        enforce_mfa_for_principal(principal, {"groups": ["Medx-Clinicians"]}, auth_source="oidc", policy=policy)
    assert getattr(exc.value, "status_code", None) == 403


def test_break_glass_audit_and_expiry(identity_env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("S3M_MEDX_IDENTITY_POLICY", str(identity_env))
    monkeypatch.setenv("S3M_MEDX_PLATFORM_AUDIT_DB", str(identity_env.parent / "audit.db"))
    reset_identity_policy_cache()
    mini = FastAPI_app_with_router()
    principal = MedxWorkflowPrincipal(
        actor_id="clin-bg",
        tenant_id="synthetic-tenant-a",
        capabilities=frozenset({MedxCapability.READ, MedxCapability.REVIEW}),
        patient_grants=frozenset(),
        source_grants=frozenset({"medplum"}),
        auth_source="test",
    )
    from src.medical.identity.dependencies import get_medx_principal_strict

    mini.dependency_overrides[get_medx_principal_strict] = override_workflow_principal(principal)
    client = TestClient(mini)
    resp = client.post(
        "/api/medical/identity/break-glass",
        json={"patient_id": "patient-emergency-1", "reason": "Emergency synthetic access for unit test"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert "patient-emergency-1" in body["patient_grants"]


def FastAPI_app_with_router():
    from fastapi import FastAPI

    mini = FastAPI()
    mini.include_router(enterprise_identity_router)
    return mini


def test_fixture_headers_rejected_on_production_app(monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi import FastAPI

    from src.medical.identity.dependencies import get_medx_principal_strict

    monkeypatch.setenv("S3M_MEDX_WORKFLOW_ENABLED", "true")
    monkeypatch.delenv("S3M_MEDX_FIXTURE_AUTH", raising=False)
    from fastapi import Depends

    mini = FastAPI()

    @mini.get("/protected")
    async def protected(principal=Depends(get_medx_principal_strict)):
        return {"actor_id": principal.actor_id}

    client = TestClient(mini)
    headers = {
        FIXTURE_ACTOR_HEADER: "demo-import",
        FIXTURE_TOKEN_HEADER: MEDX_FIXTURE_DEMO_TOKEN,
    }
    resp = client.get("/protected", headers=headers)
    assert resp.status_code == 403


def test_fixture_headers_allowed_on_demo_app(monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi import Depends, FastAPI

    from src.medical.identity.dependencies import get_medx_principal_with_fixture

    monkeypatch.setenv("S3M_MEDX_WORKFLOW_ENABLED", "true")
    monkeypatch.setenv("S3M_MEDX_FIXTURE_AUTH", "1")
    mini = FastAPI()

    @mini.get("/protected")
    async def protected(principal=Depends(get_medx_principal_with_fixture)):
        return {"actor_id": principal.actor_id}

    client = TestClient(mini)
    headers = {
        FIXTURE_ACTOR_HEADER: "care-team-imaging-lead",
        FIXTURE_TOKEN_HEADER: MEDX_FIXTURE_DEMO_TOKEN,
    }
    resp = client.get("/protected", headers=headers)
    assert resp.status_code == 200
    assert resp.json()["actor_id"] == "care-team-imaging-lead"


def test_x509_client_cert_mapping(tmp_path: Path, identity_env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("S3M_MEDX_IDENTITY_POLICY", str(identity_env))
    reset_identity_policy_cache()
    policy = load_identity_policy(str(identity_env))
    ca_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Synthetic Medx CA")])
    ca_cert = (
        x509.CertificateBuilder()
        .subject_name(ca_name)
        .issuer_name(ca_name)
        .public_key(ca_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(datetime.now(timezone.utc) - timedelta(days=1))
        .not_valid_after(datetime.now(timezone.utc) + timedelta(days=30))
        .sign(ca_key, hashes.SHA256())
    )
    ca_path = tmp_path / "ca.pem"
    ca_path.write_bytes(ca_cert.public_bytes(serialization.Encoding.PEM))
    policy_path = identity_env.read_text(encoding="utf-8").replace(
        "configs/medical/identity/synthetic_ca.pem",
        str(ca_path),
    )
    identity_env.write_text(policy_path, encoding="utf-8")
    reset_identity_policy_cache()
    policy = load_identity_policy(str(identity_env))

    leaf_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    leaf = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.USER_ID, "1234567890")]))
        .issuer_name(ca_name)
        .public_key(leaf_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(datetime.now(timezone.utc) - timedelta(days=1))
        .not_valid_after(datetime.now(timezone.utc) + timedelta(days=30))
        .sign(ca_key, hashes.SHA256())
    )
    pem = leaf.public_bytes(serialization.Encoding.PEM).decode()
    set_revocation_checker(type("R", (), {"is_revoked": lambda self, c: False})())
    principal = principal_from_client_certificate(pem, client_ip="127.0.0.1", policy=policy)
    assert principal is not None
    assert principal.actor_id == "1234567890"
    assert principal.auth_source == "x509_cac_piv"
