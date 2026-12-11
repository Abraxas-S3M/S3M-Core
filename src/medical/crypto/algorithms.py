"""MEDX crypto algorithm identifiers — versioned suites for data-at-rest agility.

Tactical context: lifelong health and genomic records must survive harvest-now-
decrypt-later adversaries; suite IDs are explicit so re-encryption migrations
never silently downgrade protection.
"""

from __future__ import annotations

from enum import Enum


class MedxCryptoSuite(str, Enum):
    """Named crypto suites for MEDX envelopes and sync bundles (MX-29)."""

    CLASSICAL_V1 = "medx-classical-v1"
    HYBRID_PQ_V1 = "medx-hybrid-pq-v1"


# Canonical algorithm labels stored on every envelope for audit and migration.
KEM_X25519 = "X25519"
KEM_ML_KEM_768 = "ML-KEM-768"
KEM_HYBRID_X25519_ML_KEM_768 = "X25519+ML-KEM-768"

AEAD_AES_256_GCM = "AES-256-GCM"
SIG_ED25519 = "Ed25519"

ENVELOPE_FORMAT_VERSION = 1

# Minimum suite rank — higher is stronger; downgrade below policy minimum is rejected.
_SUITE_RANK: dict[MedxCryptoSuite, int] = {
    MedxCryptoSuite.CLASSICAL_V1: 1,
    MedxCryptoSuite.HYBRID_PQ_V1: 2,
}


def suite_rank(suite: MedxCryptoSuite) -> int:
    return _SUITE_RANK[suite]


def algorithms_for_suite(suite: MedxCryptoSuite) -> tuple[str, str, str]:
    """Return (kem_label, aead_label, sig_label) for a suite."""
    if suite == MedxCryptoSuite.CLASSICAL_V1:
        return KEM_X25519, AEAD_AES_256_GCM, SIG_ED25519
    if suite == MedxCryptoSuite.HYBRID_PQ_V1:
        return KEM_HYBRID_X25519_ML_KEM_768, AEAD_AES_256_GCM, SIG_ED25519
    raise ValueError(f"unknown MEDX crypto suite: {suite}")
