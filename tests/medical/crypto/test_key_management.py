from __future__ import annotations

from pathlib import Path

from src.medical.crypto.classical_provider import ClassicalCryptoProvider
from src.medical.crypto.key_management import HsmKmsAdapterStub, LocalDevKeyStore, MedxCryptoKeyRing
import pytest


def test_local_dev_keystore_round_trip(tmp_path: Path) -> None:
    store = LocalDevKeyStore(tmp_path / "keys")
    provider = ClassicalCryptoProvider()
    kem = provider.generate_kem_keypair("dev-kem-1")
    sig = provider.generate_signing_keypair("dev-sig-1")
    store.store_kem_keypair(kem)
    store.store_signing_keypair(sig)

    ring = MedxCryptoKeyRing(backend=store)
    assert ring.kem_public("dev-kem-1") == kem.public_key
    assert ring.signing_secret("dev-sig-1") == sig.secret_key


def test_hsm_stub_fails_closed() -> None:
    stub = HsmKmsAdapterStub()
    provider = ClassicalCryptoProvider()
    kem = provider.generate_kem_keypair("hsm-kem")
    with pytest.raises(NotImplementedError):
        stub.store_kem_keypair(kem)
