"""Hybrid MEDX suite — X25519 + ML-KEM-768 (liboqs) with combined KDF."""

from __future__ import annotations

from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.hashes import SHA384
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from src.medical.crypto.algorithms import MedxCryptoSuite
from src.medical.crypto.classical_provider import ClassicalCryptoProvider
from src.medical.crypto.errors import MedxCryptoIntegrityError, MedxCryptoUnavailableError
from src.medical.crypto.liboqs_probe import liboqs_available
from src.medical.crypto.provider import KemEncapsulation, KemKeyPair, SigningKeyPair

_HYBRID_KEM_INFO = b"MEDX-HYBRID-KEM-v1"
_ML_KEM_MECHANISM = "Kyber768"


def _combine_kem_secrets(classical: bytes, pq: bytes) -> bytes:
    if not classical or not pq:
        raise MedxCryptoIntegrityError(
            "hybrid KEM requires both classical and PQ shared secrets"
        )
    return HKDF(
        algorithm=SHA384(),
        length=32,
        salt=None,
        info=_HYBRID_KEM_INFO,
    ).derive(classical + pq)


class HybridCryptoProvider:
    """Post-quantum-ready envelopes: dual KEM before AEAD key derivation."""

    def __init__(self) -> None:
        if not liboqs_available():
            raise MedxCryptoUnavailableError(
                "hybrid MEDX suite requires liboqs-python (ML-KEM-768); install in PQ CI job"
            )
        import oqs

        self._oqs = oqs
        self._suite = MedxCryptoSuite.HYBRID_PQ_V1
        self._classical = ClassicalCryptoProvider()

    @property
    def suite(self) -> MedxCryptoSuite:
        return self._suite

    def generate_kem_keypair(self, key_id: str) -> KemKeyPair:
        kem = self._oqs.KeyEncapsulation(_ML_KEM_MECHANISM)
        pq_public = kem.generate_keypair()
        pq_secret = kem.export_secret_key()
        classical = X25519PrivateKey.generate()
        # Wire format: pq_public_len(2) | pq_public | x25519_public(32)
        pq_len = len(pq_public).to_bytes(2, "big")
        public_combined = pq_len + pq_public + classical.public_key().public_bytes_raw()
        secret_combined = pq_secret + classical.private_bytes_raw()
        return KemKeyPair(key_id=key_id, public_key=public_combined, secret_key=secret_combined)

    def generate_signing_keypair(self, key_id: str) -> SigningKeyPair:
        return self._classical.generate_signing_keypair(key_id)

    def _split_public(self, public_key: bytes) -> tuple[bytes, bytes]:
        if len(public_key) < 34:
            raise ValueError("invalid hybrid KEM public key blob")
        pq_len = int.from_bytes(public_key[:2], "big")
        pq_pub = public_key[2 : 2 + pq_len]
        x_pub = public_key[2 + pq_len : 2 + pq_len + 32]
        if len(x_pub) != 32:
            raise ValueError("hybrid KEM missing X25519 public component")
        return pq_pub, x_pub

    def _split_secret(self, secret_key: bytes) -> tuple[bytes, bytes]:
        if len(secret_key) < 32:
            raise ValueError("invalid hybrid KEM secret key blob")
        pq_secret = secret_key[:-32]
        x_secret = secret_key[-32:]
        return pq_secret, x_secret

    def encapsulate(self, recipient_public_key: bytes) -> KemEncapsulation:
        pq_pub, x_pub = self._split_public(recipient_public_key)
        kem = self._oqs.KeyEncapsulation(_ML_KEM_MECHANISM)
        pq_ct, pq_secret = kem.encap_secret(pq_pub)

        ephemeral = X25519PrivateKey.generate()
        peer = X25519PublicKey.from_public_bytes(x_pub)
        classical_secret = ephemeral.exchange(peer)
        combined = _combine_kem_secrets(classical_secret, pq_secret)

        ct = len(pq_ct).to_bytes(2, "big") + pq_ct + ephemeral.public_key().public_bytes_raw()
        return KemEncapsulation(ciphertext=ct, shared_secret=combined)

    def decapsulate(self, ciphertext: bytes, secret_key: bytes) -> bytes:
        if len(ciphertext) < 34:
            raise ValueError("invalid hybrid KEM ciphertext")
        pq_ct_len = int.from_bytes(ciphertext[:2], "big")
        pq_ct = ciphertext[2 : 2 + pq_ct_len]
        initiator_x_pub = ciphertext[2 + pq_ct_len : 2 + pq_ct_len + 32]

        pq_secret, x_secret = self._split_secret(secret_key)
        kem = self._oqs.KeyEncapsulation(_ML_KEM_MECHANISM, secret_key=pq_secret)
        pq_shared = kem.decap_secret(pq_ct)

        private = X25519PrivateKey.from_private_bytes(x_secret)
        peer = X25519PublicKey.from_public_bytes(initiator_x_pub)
        classical_shared = private.exchange(peer)
        return _combine_kem_secrets(classical_shared, pq_shared)

    def encrypt_aes_gcm(
        self, plaintext: bytes, key: bytes, nonce: bytes, aad: bytes
    ) -> bytes:
        return self._classical.encrypt_aes_gcm(plaintext, key, nonce, aad)

    def decrypt_aes_gcm(
        self, ciphertext: bytes, key: bytes, nonce: bytes, aad: bytes
    ) -> bytes:
        return self._classical.decrypt_aes_gcm(ciphertext, key, nonce, aad)

    def sign(self, message: bytes, secret_key: bytes) -> bytes:
        return self._classical.sign(message, secret_key)

    def verify(self, message: bytes, signature: bytes, public_key: bytes) -> bool:
        return self._classical.verify(message, signature, public_key)
