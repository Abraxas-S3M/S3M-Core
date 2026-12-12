"""Grounding tests — consent + recorded knowledge fixtures under network block."""

from __future__ import annotations

from collections.abc import Iterator

import pytest


@pytest.fixture(autouse=True)
def _grounding_consent_grant(tmp_path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    from src.medical.access_lifecycle.consent_service import MedxConsentService, reset_medx_consent_service
    from src.medical.access_lifecycle.db import reset_access_lifecycle_cache
    from src.medical.platform_hooks import reset_audit_chain_for_tests

    monkeypatch.setenv("S3M_MEDX_PLATFORM_AUDIT_DB", str(tmp_path / "audit.db"))
    monkeypatch.setenv("S3M_MEDX_CONSENT_DB", str(tmp_path / "consent.db"))
    monkeypatch.setenv("S3M_MEDX_ACCESS_LIFECYCLE_DB", str(tmp_path / "lifecycle.db"))
    reset_access_lifecycle_cache()
    reset_medx_consent_service()
    reset_audit_chain_for_tests()
    MedxConsentService().create_grant(
        patient_ref="synthetic-demo",
        issuer_patient_actor_id="patient-issuer",
        grantee_type="person",
        grantee_ref="care-team-radiologist",
        categories=["care_coordination"],
        purposes=["evidence_grounding"],
    )
    yield


pytest_plugins = ["tests.medical._knowledge_fixture"]