from __future__ import annotations

import pytest

from src.medical.crypto.algorithms import KEM_HYBRID_X25519_ML_KEM_768, MedxCryptoSuite
from src.medical.crypto.envelope import open_envelope, seal_plaintext
from src.medical.crypto.liboqs_probe import liboqs_available


pytestmark = pytest.mark.skipif(not liboqs_available(), reason="liboqs not installed")


def test_hybrid_round_trip(hybrid_key_ring, synthetic_genomic_blob) -> None:
    kem_id = hybrid_key_ring._test_kem_id  # type: ignore[attr-defined]
    sig_id = hybrid_key_ring._test_sig_id  # type: ignore[attr-defined]

    envelope = seal_plaintext(
        plaintext=synthetic_genomic_blob,
        suite=MedxCryptoSuite.HYBRID_PQ_V1,
        recipient_key_id=kem_id,
        signer_key_id=sig_id,
        key_ring=hybrid_key_ring,
    )
    assert envelope.kem_algorithm == KEM_HYBRID_X25519_ML_KEM_768

    opened = open_envelope(envelope, key_ring=hybrid_key_ring)
    assert opened == synthetic_genomic_blob
