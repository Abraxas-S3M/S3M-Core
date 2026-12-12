"""FIPS mode policy tests — provider detection is mocked; no OpenSSL FIPS required."""

from __future__ import annotations

import pytest

from src.medical.crypto.algorithms import MedxCryptoSuite
from src.medical.crypto.config import load_medx_crypto_config, reset_medx_crypto_config_cache
from src.medical.crypto.errors import MedxCryptoFipsError
from src.medical.crypto.fips import (
    assert_fips_startup,
    refuse_non_fips_legacy_suite,
    set_fips_provider_active_for_tests,
)
from src.medical.crypto.envelope import seal_plaintext


def test_refuse_legacy_suite_when_fips_required(
    classical_key_ring, synthetic_genomic_blob, monkeypatch, tmp_path
) -> None:
    cfg_path = tmp_path / "medx_crypto.yaml"
    cfg_path.write_text("fips_required: true\n", encoding="utf-8")
    monkeypatch.setattr(
        "src.medical.crypto.fips.get_medx_crypto_config",
        lambda: load_medx_crypto_config(cfg_path),
    )
    set_fips_provider_active_for_tests(True)
    kem_id = classical_key_ring._test_kem_id  # type: ignore[attr-defined]
    sig_id = classical_key_ring._test_sig_id  # type: ignore[attr-defined]
    with pytest.raises(MedxCryptoFipsError):
        seal_plaintext(
            plaintext=synthetic_genomic_blob,
            suite=MedxCryptoSuite.CLASSICAL_V1,
            recipient_key_id=kem_id,
            signer_key_id=sig_id,
            key_ring=classical_key_ring,
        )
    set_fips_provider_active_for_tests(None)
    reset_medx_crypto_config_cache()


def test_fips_startup_fails_closed_when_provider_off(monkeypatch, tmp_path) -> None:
    cfg_path = tmp_path / "medx_crypto.yaml"
    cfg_path.write_text("fips_required: true\n", encoding="utf-8")
    monkeypatch.setattr(
        "src.medical.crypto.fips.get_medx_crypto_config",
        lambda: load_medx_crypto_config(cfg_path),
    )
    set_fips_provider_active_for_tests(False)
    with pytest.raises(MedxCryptoFipsError):
        assert_fips_startup()
    set_fips_provider_active_for_tests(None)


def test_refuse_helper_blocks_x25519_suite(monkeypatch, tmp_path) -> None:
    cfg_path = tmp_path / "medx_crypto.yaml"
    cfg_path.write_text("fips_required: true\n", encoding="utf-8")
    monkeypatch.setattr(
        "src.medical.crypto.fips.get_medx_crypto_config",
        lambda: load_medx_crypto_config(cfg_path),
    )
    with pytest.raises(MedxCryptoFipsError):
        refuse_non_fips_legacy_suite(MedxCryptoSuite.HYBRID_PQ_V1)
    reset_medx_crypto_config_cache()


def test_fips_classical_round_trip(synthetic_genomic_blob) -> None:
    from src.medical.crypto.fips_classical_provider import FipsClassicalCryptoProvider
    from src.medical.crypto.key_management import MedxCryptoKeyRing, synthetic_key_id
    from src.medical.crypto.envelope import open_envelope

    provider = FipsClassicalCryptoProvider()
    ring = MedxCryptoKeyRing()
    kem_id = synthetic_key_id("fkem")
    sig_id = synthetic_key_id("fsig")
    ring.register_kem(provider.generate_kem_keypair(kem_id))
    ring.register_signing(provider.generate_signing_keypair(sig_id))
    envelope = seal_plaintext(
        plaintext=synthetic_genomic_blob,
        suite=MedxCryptoSuite.CLASSICAL_FIPS_V1,
        recipient_key_id=kem_id,
        signer_key_id=sig_id,
        key_ring=ring,
    )
    assert open_envelope(envelope, key_ring=ring) == synthetic_genomic_blob
