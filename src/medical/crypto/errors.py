"""MEDX crypto errors — fail closed on policy or integrity violations."""

from __future__ import annotations


class MedxCryptoError(ValueError):
    """Base error for MEDX cryptographic operations."""


class MedxCryptoDowngradeError(MedxCryptoError):
    """Opening or migrating below the configured minimum suite is denied."""


class MedxCryptoIntegrityError(MedxCryptoError):
    """Signature, AEAD, or envelope binding verification failed."""


class MedxCryptoUnavailableError(MedxCryptoError):
    """Required primitive (e.g. liboqs for hybrid suite) is not available."""


class MedxCryptoFipsError(MedxCryptoError):
    """FIPS policy violation or FIPS provider not available when required."""
