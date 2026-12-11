"""Fixtures for MX-34 slow e2e journeys — isolated SQLite stores, no network."""

from __future__ import annotations

from pathlib import Path
from typing import Generator

import pytest

from src.medical.access_lifecycle.consent_service import MedxConsentService, reset_medx_consent_service
from src.medical.access_lifecycle.db import reset_access_lifecycle_cache
from src.medical.e2e.constants import JOURNEY_A_PATIENT, JOURNEY_B_PATIENT, JOURNEY_C_PATIENT
from src.medical.genomics.constants import PATIENT_GENOMICS_PRIMARY
from src.medical.military.store import get_military_store
from src.medical.platform_hooks import grant_consent, reset_audit_chain_for_tests
from src.medical.rpm.store import get_rpm_store
from src.medical.workflow.db import reset_connection_cache

_PATIENT_ACTOR = "e2e-patient-actor"


@pytest.fixture()
def e2e_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[Path, None, None]:
    root = tmp_path / "e2e"
    root.mkdir()
    db = root / "medx_e2e.sqlite3"
    monkeypatch.setenv("S3M_MEDX_API_ENABLED", "true")
    monkeypatch.setenv("S3M_MEDX_WORKFLOW_ENABLED", "true")
    monkeypatch.setenv("S3M_MEDX_INFERENCE_ENABLED", "false")
    monkeypatch.setenv("S3M_MEDX_DEMO_DB", str(db))
    monkeypatch.setenv("S3M_MEDX_MILITARY_DB", str(root / "military.db"))
    monkeypatch.setenv("S3M_MEDX_RPM_DB", str(root / "rpm.db"))
    monkeypatch.setenv("S3M_MEDX_PLATFORM_AUDIT_DB", str(root / "audit.db"))
    monkeypatch.setenv("S3M_MEDX_CONSENT_DB", str(root / "consent.db"))
    monkeypatch.setenv("S3M_MEDX_PATIENT_INPUTS_DB", str(root / "inputs.db"))
    monkeypatch.setenv("S3M_MEDX_REPORTS_DB", str(root / "reports.db"))
    monkeypatch.setenv("S3M_MEDX_REMINDERS_DB", str(root / "reminders.db"))
    monkeypatch.setenv("S3M_MEDX_ACCESS_LIFECYCLE_DB", str(root / "lifecycle.db"))
    reset_connection_cache()
    reset_access_lifecycle_cache()
    reset_medx_consent_service()
    reset_audit_chain_for_tests()
    get_military_store.cache_clear()
    get_rpm_store.cache_clear()
    consent = MedxConsentService()
    for patient_ref in (JOURNEY_A_PATIENT, JOURNEY_B_PATIENT, JOURNEY_C_PATIENT, PATIENT_GENOMICS_PRIMARY):
        consent.create_grant(
            patient_ref=patient_ref,
            issuer_patient_actor_id=_PATIENT_ACTOR,
            grantee_type="person",
            grantee_ref=_PATIENT_ACTOR,
            categories=["patient_reported_outcome", "lifestyle", "supplements", "mental_health", "clinical"],
            purposes=["patient_inputs_capture", "treatment", "care_coordination"],
        )
        consent.create_grant(
            patient_ref=patient_ref,
            issuer_patient_actor_id=_PATIENT_ACTOR,
            grantee_type="person",
            grantee_ref="e2e-clinician",
            categories=["patient_reported_outcome", "clinical", "care_coordination"],
            purposes=[
                "patient_inputs_capture",
                "treatment",
                "care_coordination",
                "literature_intelligence",
            ],
        )
    grant_consent(
        tenant_id="synthetic-tenant-a",
        subject_id="synthetic",
        category="care_coordination",
        purpose="military_health",
    )
    grant_consent(
        tenant_id="synthetic-tenant-a",
        subject_id="synthetic",
        category="clinical",
        purpose="care_coordination",
    )
    grant_consent(
        tenant_id="synthetic-tenant-a",
        subject_id="synthetic",
        category="clinical",
        purpose="genomics_review",
    )
    yield root
    get_military_store.cache_clear()
    get_rpm_store.cache_clear()
    reset_connection_cache()
