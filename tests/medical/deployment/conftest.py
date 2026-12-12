"""Isolated deployment profile + audit fixtures for MX-42."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.medical import platform_hooks
from src.medical.deployment.profile import reset_deployment_profile_cache


@pytest.fixture()
def deployment_audit_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    audit_db = tmp_path / "audit_chain.db"
    monkeypatch.setenv("S3M_MEDX_PLATFORM_AUDIT_DB", str(audit_db))
    monkeypatch.setenv("S3M_MEDX_DEPLOYMENT_PROFILE", "synthetic_demo")
    reset_deployment_profile_cache()
    platform_hooks.clear_pending_notifications()
    yield audit_db
    reset_deployment_profile_cache()


@pytest.fixture()
def profiles_dir() -> Path:
    return Path("configs/medical/deployment_profiles")
