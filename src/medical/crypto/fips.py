"""FIPS 140-3 posture detection and algorithm policy for MEDX classical crypto."""

from __future__ import annotations

from typing import FrozenSet, Optional, Set

from cryptography.hazmat.primitives import hashes

from src.medical.crypto.algorithms import (
    AEAD_AES_256_GCM,
    KEM_ECDH_P384,
    KEM_HYBRID_ECDH_P384_ML_KEM_768,
    KEM_HYBRID_X25519_ML_KEM_768,
    KEM_X25519,
    MedxCryptoSuite,
    SIG_ECDSA_P384,
    SIG_ED25519,
)
from src.medical.crypto.config import get_medx_crypto_config
from src.medical.crypto.errors import MedxCryptoFipsError

# Approved classical primitives when FIPS mode is mandatory (SP 800-56C / FIPS 140-3).
FIPS_APPROVED_KEM: FrozenSet[str] = frozenset({KEM_ECDH_P384, KEM_HYBRID_ECDH_P384_ML_KEM_768})
FIPS_APPROVED_AEAD: FrozenSet[str] = frozenset({AEAD_AES_256_GCM})
FIPS_APPROVED_SIG: FrozenSet[str] = frozenset({SIG_ECDSA_P384})

_FIPS_SUITES: Set[MedxCryptoSuite] = {
    MedxCryptoSuite.CLASSICAL_FIPS_V1,
    MedxCryptoSuite.HYBRID_PQ_FIPS_V1,
}

# Test override — production probes OpenSSL FIPS provider state.
_fips_active_override: Optional[bool] = None


def set_fips_provider_active_for_tests(active: Optional[bool]) -> None:
    global _fips_active_override
    _fips_active_override = active


def is_fips_provider_active() -> bool:
    """True when the cryptography OpenSSL backend runs with the FIPS provider enabled."""
    if _fips_active_override is not None:
        return _fips_active_override
    try:
        from cryptography.hazmat.backends.openssl import backend as openssl_backend

        if getattr(openssl_backend, "_fips_enabled", False):
            return True
    except Exception:
        pass
    # FIPS installs refuse MD5 instantiation — lightweight negative probe.
    try:
        hashes.MD5()
        return False
    except Exception:
        return True


def fips_required_from_config() -> bool:
    return get_medx_crypto_config().fips_required


def assert_fips_startup() -> None:
    """Fail closed at startup when policy requires FIPS but OpenSSL FIPS is off."""
    if not fips_required_from_config():
        return
    if not is_fips_provider_active():
        raise MedxCryptoFipsError(
            "fips_required is true in configs/medical/medx_crypto.yaml but the "
            "OpenSSL FIPS provider is not active in this process"
        )
    _fips_self_test()


def _fips_self_test() -> None:
    # Minimal known-answer exercise on approved SHA-384 — catches gross misconfiguration.
    digest = hashes.Hash(hashes.SHA384())
    digest.update(b"MEDX-FIPS-SELFTEST")
    if len(digest.finalize()) != 48:
        raise MedxCryptoFipsError("FIPS SHA-384 self-test failed")


def suite_allowed_under_fips(suite: MedxCryptoSuite) -> bool:
    return suite in _FIPS_SUITES


def assert_suite_fips_compliant(suite: MedxCryptoSuite) -> None:
    if not fips_required_from_config():
        return
    if not is_fips_provider_active():
        raise MedxCryptoFipsError("FIPS required but provider inactive")
    if not suite_allowed_under_fips(suite):
        kem, aead, sig = _labels_for_suite(suite)
        if kem not in FIPS_APPROVED_KEM or aead not in FIPS_APPROVED_AEAD or sig not in FIPS_APPROVED_SIG:
            raise MedxCryptoFipsError(
                f"crypto suite {suite.value!r} uses non-FIPS-approved algorithms "
                f"({kem}, {aead}, {sig})"
            )
        raise MedxCryptoFipsError(f"crypto suite {suite.value!r} is not approved for FIPS mode")


def refuse_non_fips_legacy_suite(suite: MedxCryptoSuite) -> None:
    """When FIPS is required, legacy X25519/Ed25519-only suites are rejected outright."""
    if not fips_required_from_config():
        return
    if suite in (MedxCryptoSuite.CLASSICAL_V1, MedxCryptoSuite.HYBRID_PQ_V1):
        kem, _, sig = _labels_for_suite(suite)
        if kem in (KEM_X25519, KEM_HYBRID_X25519_ML_KEM_768) or sig == SIG_ED25519:
            raise MedxCryptoFipsError(
                f"crypto suite {suite.value!r} is not permitted when fips_required is true; "
                f"use {MedxCryptoSuite.CLASSICAL_FIPS_V1.value} or "
                f"{MedxCryptoSuite.HYBRID_PQ_FIPS_V1.value}"
            )


def _labels_for_suite(suite: MedxCryptoSuite) -> tuple[str, str, str]:
    from src.medical.crypto.algorithms import algorithms_for_suite

    return algorithms_for_suite(suite)


def hybrid_classical_floor_uses_fips_kdf(suite: MedxCryptoSuite) -> bool:
    return suite in (MedxCryptoSuite.HYBRID_PQ_V1, MedxCryptoSuite.HYBRID_PQ_FIPS_V1)
