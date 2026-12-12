"""Versioned MEDX crypto envelopes for data-at-rest and sync bundles."""

from __future__ import annotations

import hashlib
import secrets
from typing import Optional

from cryptography.hazmat.primitives.hashes import SHA256, SHA384
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from src.medical.crypto.algorithms import ENVELOPE_FORMAT_VERSION, MedxCryptoSuite, algorithms_for_suite
from src.medical.crypto.fips import assert_suite_fips_compliant, refuse_non_fips_legacy_suite
from src.medical.crypto.classical_provider import ClassicalCryptoProvider
from src.medical.crypto.errors import MedxCryptoIntegrityError
from src.medical.crypto.fips_classical_provider import FipsClassicalCryptoProvider
from src.medical.crypto.fips_hybrid_provider import FipsHybridCryptoProvider
from src.medical.crypto.hybrid_provider import HybridCryptoProvider
from src.medical.crypto.key_management import MedxCryptoKeyRing
from src.medical.crypto.models import CryptoEnvelope
from src.medical.crypto.policy import MedxCryptoPolicy
from src.medical.crypto.provider import CryptoProvider

_DEK_INFO = b"MEDX-ENVELOPE-DEK-v1"
_SIGN_INFO = b"MEDX-ENVELOPE-SIGN-v1"


def get_provider_for_suite(suite: MedxCryptoSuite) -> CryptoProvider:
    if suite == MedxCryptoSuite.CLASSICAL_V1:
        return ClassicalCryptoProvider()
    if suite == MedxCryptoSuite.CLASSICAL_FIPS_V1:
        return FipsClassicalCryptoProvider()
    if suite == MedxCryptoSuite.HYBRID_PQ_V1:
        return HybridCryptoProvider()
    if suite == MedxCryptoSuite.HYBRID_PQ_FIPS_V1:
        return FipsHybridCryptoProvider()
    raise ValueError(f"unsupported suite {suite}")


def _derive_dek(shared_secret: bytes, suite: MedxCryptoSuite) -> bytes:
    if suite in (MedxCryptoSuite.CLASSICAL_FIPS_V1, MedxCryptoSuite.HYBRID_PQ_FIPS_V1):
        return HKDF(
            algorithm=SHA384(),
            length=32,
            salt=None,
            info=_DEK_INFO,
        ).derive(shared_secret)
    if suite == MedxCryptoSuite.HYBRID_PQ_V1:
        return HKDF(
            algorithm=SHA384(),
            length=32,
            salt=None,
            info=_DEK_INFO,
        ).derive(shared_secret)
    return HKDF(
        algorithm=SHA256(),
        length=32,
        salt=None,
        info=_DEK_INFO,
    ).derive(shared_secret)


def _canonical_aad(
    suite: MedxCryptoSuite,
    recipient_key_id: str,
    kem_algorithm: str,
    aead_algorithm: str,
    sig_algorithm: str,
    encapsulation: bytes,
    nonce: bytes,
    binding_aad: bytes = b"",
) -> bytes:
    parts = [
        str(ENVELOPE_FORMAT_VERSION).encode("utf-8"),
        suite.value.encode("utf-8"),
        recipient_key_id.encode("utf-8"),
        kem_algorithm.encode("utf-8"),
        aead_algorithm.encode("utf-8"),
        sig_algorithm.encode("utf-8"),
        encapsulation,
        nonce,
    ]
    if binding_aad:
        parts.append(binding_aad)
    return b"|".join(parts)


def _signing_payload(aad: bytes, ciphertext: bytes) -> bytes:
    digest = hashlib.sha256(aad).digest()
    return _SIGN_INFO + digest + ciphertext


def seal_plaintext(
    *,
    plaintext: bytes,
    suite: MedxCryptoSuite,
    recipient_key_id: str,
    signer_key_id: str,
    key_ring: MedxCryptoKeyRing,
    policy: Optional[MedxCryptoPolicy] = None,
    binding_aad: bytes = b"",
) -> CryptoEnvelope:
    """Encrypt synthetic health/genomic payload into a versioned envelope."""
    active_policy = policy or MedxCryptoPolicy()
    active_policy.assert_suite_allowed(suite)
    refuse_non_fips_legacy_suite(suite)
    assert_suite_fips_compliant(suite)

    provider = get_provider_for_suite(suite)
    kem_algo, aead_algo, sig_algo = algorithms_for_suite(suite)

    recipient_pub = key_ring.kem_public(recipient_key_id)
    enc = provider.encapsulate(recipient_pub)

    nonce = secrets.token_bytes(12)
    aad = _canonical_aad(
        suite,
        recipient_key_id,
        kem_algo,
        aead_algo,
        sig_algo,
        enc.ciphertext,
        nonce,
        binding_aad=binding_aad,
    )
    dek = _derive_dek(enc.shared_secret, suite)
    ciphertext = provider.encrypt_aes_gcm(plaintext, dek, nonce, aad)

    sign_message = _signing_payload(aad, ciphertext)
    signature = provider.sign(sign_message, key_ring.signing_secret(signer_key_id))

    return CryptoEnvelope(
        format_version=ENVELOPE_FORMAT_VERSION,
        suite_id=suite,
        kem_algorithm=kem_algo,
        aead_algorithm=aead_algo,
        sig_algorithm=sig_algo,
        recipient_key_id=recipient_key_id,
        encapsulation=enc.ciphertext,
        nonce=nonce,
        ciphertext=ciphertext,
        signature=signature,
        signer_key_id=signer_key_id,
        aad_digest=hashlib.sha256(aad).hexdigest(),
    )


def open_envelope(
    envelope: CryptoEnvelope,
    *,
    key_ring: MedxCryptoKeyRing,
    policy: Optional[MedxCryptoPolicy] = None,
    binding_aad: bytes = b"",
) -> bytes:
    """Decrypt and authenticate a MEDX envelope; rejects downgrade and tampering."""
    active_policy = policy or MedxCryptoPolicy()
    active_policy.assert_suite_allowed(envelope.suite_id)
    refuse_non_fips_legacy_suite(envelope.suite_id)
    assert_suite_fips_compliant(envelope.suite_id)

    provider = get_provider_for_suite(envelope.suite_id)
    aad = _canonical_aad(
        envelope.suite_id,
        envelope.recipient_key_id,
        envelope.kem_algorithm,
        envelope.aead_algorithm,
        envelope.sig_algorithm,
        envelope.encapsulation,
        envelope.nonce,
        binding_aad=binding_aad,
    )
    if hashlib.sha256(aad).hexdigest() != envelope.aad_digest:
        raise MedxCryptoIntegrityError("envelope AAD digest mismatch")

    sign_message = _signing_payload(aad, envelope.ciphertext)
    if not provider.verify(
        sign_message,
        envelope.signature,
        key_ring.signing_public(envelope.signer_key_id),
    ):
        raise MedxCryptoIntegrityError("envelope signature verification failed")

    kem_secret = key_ring.kem_secret(envelope.recipient_key_id)
    shared = provider.decapsulate(envelope.encapsulation, kem_secret)
    dek = _derive_dek(shared, envelope.suite_id)
    return provider.decrypt_aes_gcm(envelope.ciphertext, dek, envelope.nonce, aad)
