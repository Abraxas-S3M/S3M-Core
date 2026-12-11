from __future__ import annotations

from src.medical.crypto.algorithms import (
    AEAD_AES_256_GCM,
    KEM_X25519,
    MedxCryptoSuite,
    SIG_ED25519,
)
from src.medical.crypto.envelope import open_envelope, seal_plaintext
from src.medical.crypto.errors import MedxCryptoIntegrityError
from src.medical.crypto.policy import MedxCryptoPolicy


def test_classical_round_trip(classical_key_ring, synthetic_genomic_blob) -> None:
    kem_id = classical_key_ring._test_kem_id  # type: ignore[attr-defined]
    sig_id = classical_key_ring._test_sig_id  # type: ignore[attr-defined]

    envelope = seal_plaintext(
        plaintext=synthetic_genomic_blob,
        suite=MedxCryptoSuite.CLASSICAL_V1,
        recipient_key_id=kem_id,
        signer_key_id=sig_id,
        key_ring=classical_key_ring,
    )
    assert envelope.suite_id == MedxCryptoSuite.CLASSICAL_V1
    assert envelope.kem_algorithm == KEM_X25519
    assert envelope.aead_algorithm == AEAD_AES_256_GCM
    assert envelope.sig_algorithm == SIG_ED25519

    opened = open_envelope(envelope, key_ring=classical_key_ring)
    assert opened == synthetic_genomic_blob


def test_tampered_envelope_rejected(classical_key_ring, synthetic_genomic_blob) -> None:
    kem_id = classical_key_ring._test_kem_id  # type: ignore[attr-defined]
    sig_id = classical_key_ring._test_sig_id  # type: ignore[attr-defined]
    envelope = seal_plaintext(
        plaintext=synthetic_genomic_blob,
        suite=MedxCryptoSuite.CLASSICAL_V1,
        recipient_key_id=kem_id,
        signer_key_id=sig_id,
        key_ring=classical_key_ring,
    )
    envelope.ciphertext = envelope.ciphertext[:-1] + bytes([envelope.ciphertext[-1] ^ 0x01])
    try:
        open_envelope(envelope, key_ring=classical_key_ring)
        assert False, "expected integrity failure"
    except MedxCryptoIntegrityError:
        pass


def test_downgrade_seal_rejected(classical_key_ring, synthetic_genomic_blob) -> None:
    kem_id = classical_key_ring._test_kem_id  # type: ignore[attr-defined]
    sig_id = classical_key_ring._test_sig_id  # type: ignore[attr-defined]
    policy = MedxCryptoPolicy(minimum_suite=MedxCryptoSuite.HYBRID_PQ_V1)
    try:
        seal_plaintext(
            plaintext=synthetic_genomic_blob,
            suite=MedxCryptoSuite.CLASSICAL_V1,
            recipient_key_id=kem_id,
            signer_key_id=sig_id,
            key_ring=classical_key_ring,
            policy=policy,
        )
        assert False, "expected downgrade rejection"
    except Exception as exc:
        assert "below policy minimum" in str(exc)
