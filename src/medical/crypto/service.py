"""High-level MEDX crypto service — seal, open, and migrate envelopes."""

from __future__ import annotations

from typing import Optional

from src.medical.crypto.algorithms import MedxCryptoSuite
from src.medical.crypto.envelope import open_envelope, seal_plaintext
from src.medical.crypto.key_management import MedxCryptoKeyRing
from src.medical.crypto.migration import ReEncryptionResult, migrate_envelope
from src.medical.crypto.models import CryptoEnvelope
from src.medical.crypto.policy import MedxCryptoPolicy


class MedxCryptoService:
    """Facade for clinical data-at-rest protection (synthetic pilots only)."""

    def __init__(
        self,
        key_ring: MedxCryptoKeyRing,
        policy: Optional[MedxCryptoPolicy] = None,
    ) -> None:
        self._key_ring = key_ring
        self._policy = policy or MedxCryptoPolicy()

    @property
    def policy(self) -> MedxCryptoPolicy:
        return self._policy

    def seal(
        self,
        plaintext: bytes,
        *,
        suite: MedxCryptoSuite,
        recipient_key_id: str,
        signer_key_id: str,
    ) -> CryptoEnvelope:
        return seal_plaintext(
            plaintext=plaintext,
            suite=suite,
            recipient_key_id=recipient_key_id,
            signer_key_id=signer_key_id,
            key_ring=self._key_ring,
            policy=self._policy,
        )

    def open(self, envelope: CryptoEnvelope) -> bytes:
        return open_envelope(envelope, key_ring=self._key_ring, policy=self._policy)

    def migrate(
        self,
        envelope: CryptoEnvelope,
        *,
        target_suite: MedxCryptoSuite,
        recipient_key_id: str,
        signer_key_id: str,
    ) -> ReEncryptionResult:
        return migrate_envelope(
            envelope,
            target_suite=target_suite,
            recipient_key_id=recipient_key_id,
            signer_key_id=signer_key_id,
            key_ring=self._key_ring,
            policy=self._policy,
        )
