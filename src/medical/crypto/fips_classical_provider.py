"""FIPS-oriented classical suite — ECDH/ECDSA on P-384 with AES-256-GCM."""

from __future__ import annotations

from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import Prehashed
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from src.medical.crypto.algorithms import MedxCryptoSuite
from src.medical.crypto.errors import MedxCryptoIntegrityError
from src.medical.crypto.provider import KemEncapsulation, KemKeyPair, SigningKeyPair

_CURVE = ec.SECP384R1()
_P384_PUB_LEN = 97  # uncompressed point


class FipsClassicalCryptoProvider:
    """Approved classical algorithms for USG / FedRAMP deployments when FIPS is on."""

    def __init__(self) -> None:
        self._suite = MedxCryptoSuite.CLASSICAL_FIPS_V1

    @property
    def suite(self) -> MedxCryptoSuite:
        return self._suite

    def generate_kem_keypair(self, key_id: str) -> KemKeyPair:
        private = ec.generate_private_key(_CURVE)
        pub = private.public_key()
        pub_bytes = pub.public_bytes(
            encoding=Encoding.X962,
            format=PublicFormat.UncompressedPoint,
        )
        return KemKeyPair(
            key_id=key_id,
            public_key=pub_bytes,
            secret_key=private.private_numbers().private_value.to_bytes(48, "big"),
        )

    def generate_signing_keypair(self, key_id: str) -> SigningKeyPair:
        private = ec.generate_private_key(_CURVE)
        pub = private.public_key()
        pub_bytes = pub.public_bytes(
            encoding=Encoding.X962,
            format=PublicFormat.UncompressedPoint,
        )
        return SigningKeyPair(
            key_id=key_id,
            public_key=pub_bytes,
            secret_key=private.private_numbers().private_value.to_bytes(48, "big"),
        )

    def _load_private(self, secret_key: bytes) -> ec.EllipticCurvePrivateKey:
        value = int.from_bytes(secret_key, "big")
        return ec.derive_private_key(value, _CURVE)

    def _load_public(self, public_key: bytes) -> ec.EllipticCurvePublicKey:
        return ec.EllipticCurvePublicKey.from_encoded_point(_CURVE, public_key)

    def encapsulate(self, recipient_public_key: bytes) -> KemEncapsulation:
        ephemeral = ec.generate_private_key(_CURVE)
        peer = self._load_public(recipient_public_key)
        shared = ephemeral.exchange(ec.ECDH(), peer)
        ct = ephemeral.public_key().public_bytes(
            encoding=Encoding.X962,
            format=PublicFormat.UncompressedPoint,
        )
        return KemEncapsulation(ciphertext=ct, shared_secret=shared)

    def decapsulate(self, ciphertext: bytes, secret_key: bytes) -> bytes:
        private = self._load_private(secret_key)
        peer = self._load_public(ciphertext)
        return private.exchange(ec.ECDH(), peer)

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
        except Exception as exc:
            raise MedxCryptoIntegrityError("AEAD decryption failed") from exc

    def sign(self, message: bytes, secret_key: bytes) -> bytes:
        private = self._load_private(secret_key)
        digest = hashes.Hash(hashes.SHA384())
        digest.update(message)
        return private.sign(digest.finalize(), ec.ECDSA(Prehashed(hashes.SHA384())))

    def verify(self, message: bytes, signature: bytes, public_key: bytes) -> bool:
        try:
            public = self._load_public(public_key)
            digest = hashes.Hash(hashes.SHA384())
            digest.update(message)
            public.verify(signature, digest.finalize(), ec.ECDSA(Prehashed(hashes.SHA384())))
            return True
        except Exception:
            return False
