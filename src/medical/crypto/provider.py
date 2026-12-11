"""CryptoProvider interface — KEM, AEAD, and signature primitives for MEDX."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from src.medical.crypto.algorithms import MedxCryptoSuite


@dataclass(frozen=True)
class KemKeyPair:
    key_id: str
    public_key: bytes
    secret_key: bytes


@dataclass(frozen=True)
class SigningKeyPair:
    key_id: str
    public_key: bytes
    secret_key: bytes


@dataclass(frozen=True)
class KemEncapsulation:
    ciphertext: bytes
    shared_secret: bytes


class CryptoProvider(Protocol):
    """Agile crypto backend selected by suite identifier."""

    @property
    def suite(self) -> MedxCryptoSuite: ...

    def generate_kem_keypair(self, key_id: str) -> KemKeyPair: ...

    def generate_signing_keypair(self, key_id: str) -> SigningKeyPair: ...

    def encapsulate(self, recipient_public_key: bytes) -> KemEncapsulation: ...

    def decapsulate(self, ciphertext: bytes, secret_key: bytes) -> bytes: ...

    def encrypt_aes_gcm(
        self, plaintext: bytes, key: bytes, nonce: bytes, aad: bytes
    ) -> bytes: ...

    def decrypt_aes_gcm(
        self, ciphertext: bytes, key: bytes, nonce: bytes, aad: bytes
    ) -> bytes: ...

    def sign(self, message: bytes, secret_key: bytes) -> bytes: ...

    def verify(self, message: bytes, signature: bytes, public_key: bytes) -> bool: ...
