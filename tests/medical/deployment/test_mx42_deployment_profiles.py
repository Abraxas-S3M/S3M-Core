"""MX-42 deployment profile loader and consistency validation."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from src.medical.deployment.profile import (
    DeploymentProfileError,
    load_deployment_profile,
    validate_all_bundled_profiles,
)


def test_all_bundled_profiles_validate(profiles_dir: Path) -> None:
    report = validate_all_bundled_profiles(profiles_dir=profiles_dir)
    assert report.errors == []
    assert len(report.loaded) == 6
    assert set(report.loaded) == {
        "synthetic_demo",
        "onprem_airgapped",
        "us_gov_il4",
        "us_gov_il5",
        "ksa_sovereign",
        "eu_sovereign",
    }


def test_ksa_profile_rejects_us_model_provider(tmp_path: Path) -> None:
    bad = {
        "profile_id": "ksa_sovereign",
        "data_region": "KSA",
        "minimum_crypto_suite": "medx-hybrid-pq-v1",
        "outbound": {
            "knowledge": {"allowed_hosts": [], "host_regions": {}},
            "model_providers": {
                "allowed_hosts": ["api.x.ai"],
                "host_regions": {"api.x.ai": "US"},
            },
            "notifications": {"allowed_hosts": [], "host_regions": {}},
        },
    }
    path = tmp_path / "ksa_sovereign.yaml"
    path.write_text(yaml.dump(bad), encoding="utf-8")
    with pytest.raises(DeploymentProfileError):
        load_deployment_profile("ksa_sovereign", profiles_dir=tmp_path)


def test_synthetic_demo_allows_us_knowledge_host(profiles_dir: Path) -> None:
    profile = load_deployment_profile("synthetic_demo", profiles_dir=profiles_dir)
    policy = profile.outbound_policy("knowledge")
    assert policy.allows_host("eutils.ncbi.nlm.nih.gov")
