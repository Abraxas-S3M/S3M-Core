"""Fixtures for military health tests (MX-27)."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.medical import platform_hooks
from src.medical.military.store import MilitaryStore, get_military_store
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.principal import MedxWorkflowPrincipal, principal_from_mapping


@pytest.fixture()
def isolated_military_store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> MilitaryStore:
    db = tmp_path / "military.db"
    audit_db = tmp_path / "audit.db"
    consent_db = tmp_path / "consent.db"
    monkeypatch.setenv("S3M_MEDX_MILITARY_DB", str(db))
    monkeypatch.setenv("S3M_MEDX_PLATFORM_AUDIT_DB", str(audit_db))
    monkeypatch.setenv("S3M_MEDX_CONSENT_DB", str(consent_db))
    get_military_store.cache_clear()
    platform_hooks.grant_consent(
        tenant_id="synthetic-tenant-a",
        subject_id="synthetic",
        category="care_coordination",
        purpose="military_health",
    )
    store = MilitaryStore(str(db))
    store.seed_synthetic_fixtures()
    return store


def make_commander() -> MedxWorkflowPrincipal:
    principal = principal_from_mapping(
        "syn-commander",
        {
            "tenant_id": "synthetic-tenant-a",
            "capabilities": [MedxCapability.OPERATIONAL_METRICS.value],
            "patient_grants": ["*"],
            "source_grants": ["*"],
        },
        auth_source="test",
    )
    assert principal is not None
    return principal


def make_clinician() -> MedxWorkflowPrincipal:
    principal = principal_from_mapping(
        "syn-clinician",
        {
            "tenant_id": "synthetic-tenant-a",
            "capabilities": [MedxCapability.READ.value, MedxCapability.REVIEW.value],
            "patient_grants": ["syn-member-*"],
            "source_grants": ["*"],
        },
        auth_source="test",
    )
    assert principal is not None
    return principal
