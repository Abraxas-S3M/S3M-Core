"""FIPS classical floor for hybrid PQ — ECDH P-384 + ML-KEM-768 via SHA-384 HKDF."""

from __future__ import annotations

from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.hashes import SHA384
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from src.medical.crypto.algorithms import MedxCryptoSuite
from src.medical.crypto.errors import MedxCryptoIntegrityError, MedxCryptoUnavailableError
from src.medical.crypto.fips_classical_provider import FipsClassicalCryptoProvider, _P384_PUB_LEN
from src.medical.crypto.hybrid_provider import _ML_KEM_MECHANISM
from src.medical.crypto.liboqs_probe import liboqs_available
from src.medical.crypto.provider import KemEncapsulation, KemKeyPair, SigningKeyPair

_HYBRID_FIPS_KEM_INFO = b"MEDX-HYBRID-FIPS-KEM-v1"


def _combine_kem_secrets(classical: bytes, pq: bytes) -> bytes:
    if not classical or not pq:
        raise MedxCryptoIntegrityError(
            "hybrid KEM requires both classical and PQ shared secrets"
        )
    return HKDF(
        algorithm=SHA384(),
        length=32,
        salt=None,
        info=_HYBRID_FIPS_KEM_INFO,
    ).derive(classical + pq)


class FipsHybridCryptoProvider:
    """PQ layer sits on a FIPS-validated ECDH floor — PQ alone never protects data."""

    def __init__(self) -> None:
        if not liboqs_available():
            raise MedxCryptoUnavailableError(
                "hybrid FIPS MEDX suite requires liboqs-python (ML-KEM-768)"
            )
        import oqs

        self._oqs = oqs
        self._suite = MedxCryptoSuite.HYBRID_PQ_FIPS_V1
        self._classical = FipsClassicalCryptoProvider()

    @property
    def suite(self) -> MedxCryptoSuite:
        return self._suite

    def generate_kem_keypair(self, key_id: str) -> KemKeyPair:
        kem = self._oqs.KeyEncapsulation(_ML_KEM_MECHANISM)
        pq_public = kem.generate_keypair()
        pq_secret = kem.export_secret_key()
        classical = ec.generate_private_key(ec.SECP384R1())
        pq_len = len(pq_public).to_bytes(2, "big")
        p384_pub = classical.public_key().public_bytes(
            encoding=Encoding.X962,
            format=PublicFormat.UncompressedPoint,
        )
        public_combined = pq_len + pq_public + p384_pub
        secret_combined = pq_secret + classical.private_numbers().private_value.to_bytes(48, "big")
        return KemKeyPair(key_id=key_id, public_key=public_combined, secret_key=secret_combined)

    def generate_signing_keypair(self, key_id: str) -> SigningKeyPair:
        return self._classical.generate_signing_keypair(key_id)

    def _split_public(self, public_key: bytes) -> tuple[bytes, bytes]:
        if len(public_key) < 4:
            raise ValueError("invalid hybrid FIPS KEM public key blob")
        pq_len = int.from_bytes(public_key[:2], "big")
        pq_pub = public_key[2 : 2 + pq_len]
        p384_pub = public_key[2 + pq_len : 2 + pq_len + _P384_PUB_LEN]
        if len(p384_pub) != _P384_PUB_LEN:
            raise ValueError("hybrid FIPS KEM missing P-384 public component")
        return pq_pub, p384_pub

    def _split_secret(self, secret_key: bytes) -> tuple[bytes, bytes]:
        if len(secret_key) < 48:
            raise ValueError("invalid hybrid FIPS KEM secret key blob")
        pq_secret = secret_key[:-48]
        p384_secret = secret_key[-48:]
        return pq_secret, p384_secret

    def encapsulate(self, recipient_public_key: bytes) -> KemEncapsulation:
        pq_pub, p384_pub = self._split_public(recipient_public_key)
        kem = self._oqs.KeyEncapsulation(_ML_KEM_MECHANISM)
        pq_ct, pq_secret = kem.encap_secret(pq_pub)

        ephemeral = ec.generate_private_key(ec.SECP384R1())
        peer = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP384R1(), p384_pub)
        classical_secret = ephemeral.exchange(ec.ECDH(), peer)
        combined = _combine_kem_secrets(classical_secret, pq_secret)

        initiator_pub = ephemeral.public_key().public_bytes(
            encoding=Encoding.X962,
            format=PublicFormat.UncompressedPoint,
        )
        ct = len(pq_ct).to_bytes(2, "big") + pq_ct + initiator_pub
        return KemEncapsulation(ciphertext=ct, shared_secret=combined)

    def decapsulate(self, ciphertext: bytes, secret_key: bytes) -> bytes:
        if len(ciphertext) < 4:
            raise ValueError("invalid hybrid FIPS KEM ciphertext")
        pq_ct_len = int.from_bytes(ciphertext[:2], "big")
        pq_ct = ciphertext[2 : 2 + pq_ct_len]
        initiator_pub = ciphertext[2 + pq_ct_len : 2 + pq_ct_len + _P384_PUB_LEN]

        pq_secret, p384_secret = self._split_secret(secret_key)
        kem = self._oqs.KeyEncapsulation(_ML_KEM_MECHANISM, secret_key=pq_secret)
        pq_shared = kem.decap_secret(pq_ct)

        private_value = int.from_bytes(p384_secret, "big")
        private = ec.derive_private_key(private_value, ec.SECP384R1())
        peer = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP384R1(), initiator_pub)
        classical_shared = private.exchange(ec.ECDH(), peer)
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
