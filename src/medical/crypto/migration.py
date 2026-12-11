"""Re-encryption jobs to migrate MEDX envelopes between crypto suites."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from src.medical.crypto.algorithms import MedxCryptoSuite
from src.medical.crypto.envelope import open_envelope, seal_plaintext
from src.medical.crypto.key_management import MedxCryptoKeyRing
from src.medical.crypto.models import CryptoEnvelope
from src.medical.crypto.policy import MedxCryptoPolicy


@dataclass(frozen=True)
class ReEncryptionResult:
    """Outcome of a single envelope migration."""

    envelope: CryptoEnvelope
    changed: bool
    prior_suite: MedxCryptoSuite


def migrate_envelope(
    envelope: CryptoEnvelope,
    *,
    target_suite: MedxCryptoSuite,
    recipient_key_id: str,
    signer_key_id: str,
    key_ring: MedxCryptoKeyRing,
    policy: Optional[MedxCryptoPolicy] = None,
) -> ReEncryptionResult:
    """Re-wrap payload under target_suite; idempotent when already at target."""
    active_policy = policy or MedxCryptoPolicy(minimum_suite=target_suite)
    active_policy.assert_suite_allowed(target_suite)

    prior = envelope.suite_id
    if prior == target_suite:
        return ReEncryptionResult(envelope=envelope, changed=False, prior_suite=prior)

    plaintext = open_envelope(envelope, key_ring=key_ring, policy=MedxCryptoPolicy())
    resealed = seal_plaintext(
        plaintext=plaintext,
        suite=target_suite,
        recipient_key_id=recipient_key_id,
        signer_key_id=signer_key_id,
        key_ring=key_ring,
        policy=active_policy,
    )
    resealed.migrated_from_suite = prior
    return ReEncryptionResult(envelope=resealed, changed=True, prior_suite=prior)
