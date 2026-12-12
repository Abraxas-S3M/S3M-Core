"""MX-42 residency guard — profile egress and cross-border basis."""

from __future__ import annotations

import sqlite3

import pytest

from src.medical.deployment.profile import load_deployment_profile, reset_deployment_profile_cache
from src.medical.deployment.residency import (
    ResidencyDeniedError,
    assert_host_residency_allowed,
    egress_transfer_basis,
)
from src.medical.knowledge.egress import KnowledgeEgressClient, KnowledgeEgressDeniedError
from tests.medical.knowledge.conftest import FixtureKnowledgeTransport


def test_cross_border_blocked_without_basis(deployment_audit_db, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("S3M_MEDX_DEPLOYMENT_PROFILE", "eu_sovereign")
    reset_deployment_profile_cache()
    with pytest.raises(ResidencyDeniedError):
        assert_host_residency_allowed("api.x.ai", category="model_providers")


def test_cross_border_allowed_with_transfer_basis(tmp_path, deployment_audit_db, monkeypatch: pytest.MonkeyPatch) -> None:
    import yaml

    extended = tmp_path / "profiles"
    extended.mkdir()
    doc = {
        "profile_id": "eu_cross_border_fixture",
        "data_region": "EU",
        "minimum_crypto_suite": "medx-hybrid-pq-v1",
        "approved_transfer_mechanisms": ["GDPR_SCC_2021_MODULE_TWO"],
        "outbound": {
            "knowledge": {
                "allowed_hosts": ["eutils.ncbi.nlm.nih.gov"],
                "host_regions": {"eutils.ncbi.nlm.nih.gov": "US"},
            },
            "model_providers": {"allowed_hosts": [], "host_regions": {}},
            "notifications": {"allowed_hosts": [], "host_regions": {}},
        },
    }
    (extended / "eu_cross_border_fixture.yaml").write_text(yaml.dump(doc), encoding="utf-8")
    monkeypatch.setenv("S3M_MEDX_DEPLOYMENT_PROFILES_DIR", str(extended))
    monkeypatch.setenv("S3M_MEDX_DEPLOYMENT_PROFILE", "eu_cross_border_fixture")
    reset_deployment_profile_cache()

    with pytest.raises(ResidencyDeniedError):
        assert_host_residency_allowed("eutils.ncbi.nlm.nih.gov", category="knowledge")

    with egress_transfer_basis("GDPR_SCC_2021_MODULE_TWO"):
        assert_host_residency_allowed("eutils.ncbi.nlm.nih.gov", category="knowledge")

    conn = sqlite3.connect(deployment_audit_db)
    row = conn.execute(
        "SELECT event, payload_json FROM platform_audit WHERE domain='deployment' ORDER BY seq DESC LIMIT 1"
    ).fetchone()
    conn.close()
    assert row is not None
    assert row[0] == "residency_egress_decision"
    assert "allow_cross_border" in row[1]


def test_knowledge_egress_enforces_airgap_profile(deployment_audit_db, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("S3M_MEDX_DEPLOYMENT_PROFILE", "onprem_airgapped")
    reset_deployment_profile_cache()
    profile = load_deployment_profile("onprem_airgapped")
    client = KnowledgeEgressClient(profile.outbound_policy("knowledge").allowed_hosts, transport=FixtureKnowledgeTransport())
    with pytest.raises((ResidencyDeniedError, KnowledgeEgressDeniedError)):
        client.get_text("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi")
