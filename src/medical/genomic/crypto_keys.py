"""Synthetic genomic field-encryption key ring — dev/test; production uses CMK-mapped tenants."""

from __future__ import annotations

from functools import lru_cache
from typing import Tuple

from src.medical.crypto.classical_provider import ClassicalCryptoProvider
from src.medical.crypto.key_management import MedxCryptoKeyRing

_GENOMIC_KEM_ID = "genomic-field-kem-v1"
_GENOMIC_SIG_ID = "genomic-field-sig-v1"


@lru_cache(maxsize=1)
def get_genomic_field_key_ring() -> MedxCryptoKeyRing:
    provider = ClassicalCryptoProvider()
    ring = MedxCryptoKeyRing()
    ring.register_kem(provider.generate_kem_keypair(_GENOMIC_KEM_ID))
    ring.register_signing(provider.generate_signing_keypair(_GENOMIC_SIG_ID))
    return ring


def genomic_field_key_ids() -> Tuple[str, str]:
    return _GENOMIC_KEM_ID, _GENOMIC_SIG_ID


def reset_genomic_field_key_ring_cache() -> None:
    get_genomic_field_key_ring.cache_clear()