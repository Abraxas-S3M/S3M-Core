from __future__ import annotations

from pathlib import Path

import pytest

from src.medical.access_lifecycle.consent_service import MedxConsentService, reset_medx_consent_service
from src.medical.access_lifecycle.db import reset_access_lifecycle_cache
from src.medical.crypto.classical_provider import ClassicalCryptoProvider
from src.medical.crypto.key_management import MedxCryptoKeyRing, synthetic_key_id
from src.medical.ddil_sync.service import DdilSyncService
from src.medical.ddil_sync.store import DdilSyncStore
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.principal import MedxWorkflowPrincipal

PATIENT = "synthetic"
CLINICIAN = "care-team-coordinator"
PATIENT_ACTOR = "demo-patient-synthetic"


@pytest.fixture()
def ddil_consent_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db = tmp_path / "consent.sqlite3"
    monkeypatch.setenv("S3M_MEDX_ACCESS_LIFECYCLE_DB", str(db))
    reset_access_lifecycle_cache()
    reset_medx_consent_service()
    MedxConsentService().create_grant(
        patient_ref=PATIENT,
        issuer_patient_actor_id=PATIENT_ACTOR,
        grantee_type="person",
        grantee_ref=CLINICIAN,
        categories=["clinical"],
        purposes=["care_coordination"],
    )
    yield db
    reset_medx_consent_service()
    reset_access_lifecycle_cache()


@pytest.fixture
def ddil_principal(ddil_consent_db) -> MedxWorkflowPrincipal:  # noqa: ANN001
    return MedxWorkflowPrincipal(
        actor_id=CLINICIAN,
        tenant_id="synthetic-tenant-a",
        capabilities=frozenset({MedxCapability.READ}),
        patient_grants=frozenset({PATIENT, "synthetic-*"}),
        source_grants=frozenset({"*"}),
        auth_source="test",
    )


@pytest.fixture
def ddil_key_ring() -> MedxCryptoKeyRing:
    provider = ClassicalCryptoProvider()
    ring = MedxCryptoKeyRing()
    kem_id = synthetic_key_id("kem")
    sig_id = synthetic_key_id("sig")
    ring.register_kem(provider.generate_kem_keypair(kem_id))
    ring.register_signing(provider.generate_signing_keypair(sig_id))
    ring._test_kem_id = kem_id  # type: ignore[attr-defined]
    ring._test_sig_id = sig_id  # type: ignore[attr-defined]
    return ring


@pytest.fixture
def ddil_node_a(ddil_consent_db, ddil_key_ring: MedxCryptoKeyRing) -> DdilSyncService:  # noqa: ANN001
    return DdilSyncService(
        store=DdilSyncStore(":memory:"),
        key_ring=ddil_key_ring,
        node_id="node-alpha",
    )


@pytest.fixture
def ddil_node_b(ddil_consent_db, ddil_key_ring: MedxCryptoKeyRing) -> DdilSyncService:  # noqa: ANN001
    return DdilSyncService(
        store=DdilSyncStore(":memory:"),
        key_ring=ddil_key_ring,
        node_id="node-bravo",
    )
