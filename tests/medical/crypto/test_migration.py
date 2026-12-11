from __future__ import annotations

import pytest

from src.medical.crypto.algorithms import MedxCryptoSuite
from src.medical.crypto.envelope import open_envelope, seal_plaintext
from src.medical.crypto.liboqs_probe import liboqs_available
from src.medical.crypto.migration import migrate_envelope
from src.medical.crypto.policy import MedxCryptoPolicy


def test_migration_classical_stays_idempotent(classical_key_ring, synthetic_genomic_blob) -> None:
    kem_id = classical_key_ring._test_kem_id  # type: ignore[attr-defined]
    sig_id = classical_key_ring._test_sig_id  # type: ignore[attr-defined]
    envelope = seal_plaintext(
        plaintext=synthetic_genomic_blob,
        suite=MedxCryptoSuite.CLASSICAL_V1,
        recipient_key_id=kem_id,
        signer_key_id=sig_id,
        key_ring=classical_key_ring,
    )
    result = migrate_envelope(
        envelope,
        target_suite=MedxCryptoSuite.CLASSICAL_V1,
        recipient_key_id=kem_id,
        signer_key_id=sig_id,
        key_ring=classical_key_ring,
    )
    assert result.changed is False
    assert result.envelope is envelope


@pytest.mark.skipif(not liboqs_available(), reason="liboqs not installed")
def test_migration_to_hybrid_and_back(
    classical_key_ring, hybrid_key_ring, synthetic_genomic_blob
) -> None:
    from src.medical.crypto.key_management import MedxCryptoKeyRing

    c_kem = classical_key_ring._test_kem_id  # type: ignore[attr-defined]
    c_sig = classical_key_ring._test_sig_id  # type: ignore[attr-defined]
    h_kem = hybrid_key_ring._test_kem_id  # type: ignore[attr-defined]
    h_sig = hybrid_key_ring._test_sig_id  # type: ignore[attr-defined]

    combined = MedxCryptoKeyRing()
    for kid in (c_kem, h_kem):
        combined.register_kem(
            classical_key_ring._kem[c_kem] if kid == c_kem else hybrid_key_ring._kem[h_kem]
        )
    for sid in (c_sig, h_sig):
        combined.register_signing(
            classical_key_ring._sig[c_sig] if sid == c_sig else hybrid_key_ring._sig[h_sig]
        )

    original = seal_plaintext(
        plaintext=synthetic_genomic_blob,
        suite=MedxCryptoSuite.CLASSICAL_V1,
        recipient_key_id=c_kem,
        signer_key_id=c_sig,
        key_ring=combined,
    )

    upgraded = migrate_envelope(
        original,
        target_suite=MedxCryptoSuite.HYBRID_PQ_V1,
        recipient_key_id=h_kem,
        signer_key_id=h_sig,
        key_ring=combined,
        policy=MedxCryptoPolicy(minimum_suite=MedxCryptoSuite.HYBRID_PQ_V1),
    )
    assert upgraded.changed is True
    assert upgraded.envelope.suite_id == MedxCryptoSuite.HYBRID_PQ_V1
    assert upgraded.envelope.migrated_from_suite == MedxCryptoSuite.CLASSICAL_V1
    opened = open_envelope(
        upgraded.envelope,
        key_ring=combined,
        policy=MedxCryptoPolicy(minimum_suite=MedxCryptoSuite.HYBRID_PQ_V1),
    )
    assert opened == synthetic_genomic_blob

    again = migrate_envelope(
        upgraded.envelope,
        target_suite=MedxCryptoSuite.HYBRID_PQ_V1,
        recipient_key_id=h_kem,
        signer_key_id=h_sig,
        key_ring=combined,
        policy=MedxCryptoPolicy(minimum_suite=MedxCryptoSuite.HYBRID_PQ_V1),
    )
    assert again.changed is False
