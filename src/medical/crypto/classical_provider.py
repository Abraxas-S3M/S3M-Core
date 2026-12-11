"""Classical MEDX crypto suite — X25519 KEM, AES-256-GCM, Ed25519 signatures."""

from __future__ import annotations


from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from src.medical.crypto.algorithms import MedxCryptoSuite
from src.medical.crypto.errors import MedxCryptoIntegrityError
from src.medical.crypto.provider import KemEncapsulation, KemKeyPair, SigningKeyPair


class ClassicalCryptoProvider:
    """Production-ready classical suite for dev/staging and legacy envelopes."""

    def __init__(self) -> None:
        self._suite = MedxCryptoSuite.CLASSICAL_V1

    @property
    def suite(self) -> MedxCryptoSuite:
        return self._suite

    def generate_kem_keypair(self, key_id: str) -> KemKeyPair:
        private = X25519PrivateKey.generate()
        return KemKeyPair(
            key_id=key_id,
            public_key=private.public_key().public_bytes_raw(),
            secret_key=private.private_bytes_raw(),
        )

    def generate_signing_keypair(self, key_id: str) -> SigningKeyPair:
        private = Ed25519PrivateKey.generate()
        return SigningKeyPair(
            key_id=key_id,
            public_key=private.public_key().public_bytes_raw(),
            secret_key=private.private_bytes_raw(),
        )

    def encapsulate(self, recipient_public_key: bytes) -> KemEncapsulation:
        ephemeral = X25519PrivateKey.generate()
        peer = X25519PublicKey.from_public_bytes(recipient_public_key)
        shared = ephemeral.exchange(peer)
        ct = ephemeral.public_key().public_bytes_raw()
        return KemEncapsulation(ciphertext=ct, shared_secret=shared)

    def decapsulate(self, ciphertext: bytes, secret_key: bytes) -> bytes:
        private = X25519PrivateKey.from_private_bytes(secret_key)
        peer = X25519PublicKey.from_public_bytes(ciphertext)
        return private.exchange(peer)

    def encrypt_aes_gcm(
        self, plaintext: bytes, key: bytes, nonce: bytes, aad: bytes
    ) -> bytes:
        if len(key) != 32:
            raise ValueError("AES-256-GCM requires a 32-byte key")
        return AESGCM(key).encrypt(nonce, plaintext, aad)

    def decrypt_aes_gcm(
        self, ciphertext: bytes, key: bytes, nonce: bytes, aad: bytes
    ) -> bytes:
        if len(key) != 32:
            raise ValueError("AES-256-GCM requires a 32-byte key")
        try:
            return AESGCM(key).decrypt(nonce, ciphertext, aad)
        except Exception as exc:  # cryptography raises InvalidTag
            raise MedxCryptoIntegrityError("AEAD decryption failed") from exc

    def sign(self, message: bytes, secret_key: bytes) -> bytes:
        private = Ed25519PrivateKey.from_private_bytes(secret_key)
        return private.sign(message)

    def verify(self, message: bytes, signature: bytes, public_key: bytes) -> bool:
        try:
            public = Ed25519PublicKey.from_public_bytes(public_key)
            public.verify(signature, message)
            return True
        except Exception:
            return False
