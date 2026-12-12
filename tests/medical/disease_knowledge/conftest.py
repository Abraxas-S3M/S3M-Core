"""Shared fixtures for disease_knowledge tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.medical._mx13_consent import seed_clinician_care_coordination


@pytest.fixture()
def precision_consent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    consent_db = tmp_path / "consent.db"
    audit_db = tmp_path / "audit.db"
    monkeypatch.setenv("S3M_MEDX_CONSENT_DB", str(consent_db))
    monkeypatch.setenv("S3M_MEDX_PLATFORM_AUDIT_DB", str(audit_db))
    monkeypatch.setenv("S3M_MEDX_ACCESS_LIFECYCLE_DB", str(consent_db))
    seed_clinician_care_coordination(
        db_path=str(consent_db),
        clinician_actor="care-team-test",
        patient_refs=("patient-synthetic", "patient-demo-genomics-primary"),
    )
