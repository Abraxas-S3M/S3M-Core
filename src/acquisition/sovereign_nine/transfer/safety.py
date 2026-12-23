"""Acquisition destination guards — quarantine-only writes to s3m-vault."""

from __future__ import annotations

_APPROVED_BUCKET = "s3m-vault"
_QUARANTINE_PREFIX = "s3m-core-models/01-quarantine-original/"
_FORBIDDEN_PREFIX_FRAGMENTS = (
    "project-tigon",
    "project_tigon",
    "tigon/",
    "mistral-le-chonk/",
    "le-chonk/",
)


class AcquisitionSafetyError(ValueError):
    """Raised when a transfer would violate sovereign nine storage policy."""


def normalize_object_key(key: str) -> str:
    return key.strip().lstrip("/")


def validate_acquisition_destination(*, bucket_name: str, remote_key: str) -> str:
    """Fail closed unless the object lands in approved quarantine prefixes."""
    bucket = (bucket_name or "").strip()
    if bucket != _APPROVED_BUCKET:
        raise AcquisitionSafetyError(
            f"refusing acquisition write to bucket {bucket!r}; only {_APPROVED_BUCKET!r} is approved"
        )
    key = normalize_object_key(remote_key)
    lower = key.lower()
    if not key.startswith(_QUARANTINE_PREFIX):
        raise AcquisitionSafetyError(
            f"refusing acquisition write outside quarantine prefix {_QUARANTINE_PREFIX!r}: {key!r}"
        )
    for forbidden in _FORBIDDEN_PREFIX_FRAGMENTS:
        if forbidden in lower:
            raise AcquisitionSafetyError(f"refusing acquisition write into protected prefix fragment {forbidden!r}")
    return key