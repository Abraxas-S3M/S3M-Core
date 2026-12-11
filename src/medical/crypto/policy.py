"""MEDX crypto policy — minimum suite enforcement (fail closed on downgrade)."""

from __future__ import annotations

from dataclasses import dataclass

from src.medical.crypto.algorithms import MedxCryptoSuite, suite_rank
from src.medical.crypto.errors import MedxCryptoDowngradeError


@dataclass(frozen=True)
class MedxCryptoPolicy:
    """Site-level minimum protection for persisted health/genomic payloads."""

    minimum_suite: MedxCryptoSuite = MedxCryptoSuite.CLASSICAL_V1

    def assert_suite_allowed(self, suite: MedxCryptoSuite) -> None:
        if suite_rank(suite) < suite_rank(self.minimum_suite):
            raise MedxCryptoDowngradeError(
                f"crypto suite {suite.value!r} is below policy minimum "
                f"{self.minimum_suite.value!r}"
            )
