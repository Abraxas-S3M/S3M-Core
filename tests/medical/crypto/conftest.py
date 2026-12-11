"""Shared fixtures for MEDX crypto tests."""

from __future__ import annotations

import pytest

from src.medical.crypto.algorithms import MedxCryptoSuite
from src.medical.crypto.classical_provider import ClassicalCryptoProvider
from src.medical.crypto.key_management import MedxCryptoKeyRing, synthetic_key_id
from src.medical.crypto.liboqs_probe import liboqs_available


@pytest.fixture
def classical_key_ring() -> MedxCryptoKeyRing:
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
def hybrid_key_ring():
    if not liboqs_available():
        pytest.skip("liboqs not installed")
    from src.medical.crypto.hybrid_provider import HybridCryptoProvider

    provider = HybridCryptoProvider()
    ring = MedxCryptoKeyRing()
    kem_id = synthetic_key_id("hkem")
    sig_id = synthetic_key_id("hsig")
    ring.register_kem(provider.generate_kem_keypair(kem_id))
    ring.register_signing(provider.generate_signing_keypair(sig_id))
    ring._test_kem_id = kem_id  # type: ignore[attr-defined]
    ring._test_sig_id = sig_id  # type: ignore[attr-defined]
    return ring


@pytest.fixture
def synthetic_genomic_blob() -> bytes:
    return b"SYNTHETIC_GENOMIC_PANEL_v1:ACGT...DRAFT-clinician-review-required"
