"""Precision module test fixtures (MX-21)."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.medical import platform_hooks
import src.medical.precision.treatment_route_service as trs_module


@pytest.fixture()
def isolated_precision_dbs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    audit_db = tmp_path / "audit.db"
    consent_db = tmp_path / "consent.db"
    scores_db = tmp_path / "scores.db"
    outcomes_db = tmp_path / "outcomes.db"
    monkeypatch.setenv("S3M_MEDX_PLATFORM_AUDIT_DB", str(audit_db))
    monkeypatch.setenv("S3M_MEDX_CONSENT_DB", str(consent_db))
    monkeypatch.setenv("S3M_MEDX_PRECISION_SCORES_DB", str(scores_db))
    monkeypatch.setenv("S3M_MEDX_PRECISION_OUTCOMES_DB", str(outcomes_db))
    trs_module._service = None
    platform_hooks.clear_i18n_cache()
    platform_hooks.grant_consent(
        tenant_id="synthetic-tenant-a",
        subject_id="patient-syn-1",
        category="care_coordination",
        purpose="precision_treatment_scoring",
    )
    platform_hooks.grant_consent(
        tenant_id="synthetic-tenant-a",
        subject_id="patient-syn-1",
        category="care_coordination",
        purpose="precision_outcome_learning",
    )
    yield scores_db, outcomes_db
