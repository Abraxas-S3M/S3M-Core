"""Pydantic models for versioned MEDX crypto envelopes."""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field

from src.medical.crypto.algorithms import ENVELOPE_FORMAT_VERSION, MedxCryptoSuite


class CryptoEnvelope(BaseModel):
    """Versioned sealed payload — algorithm IDs are mandatory for agility audits."""

    format_version: int = Field(default=ENVELOPE_FORMAT_VERSION, ge=1)
    suite_id: MedxCryptoSuite
    kem_algorithm: str
    aead_algorithm: str
    sig_algorithm: str
    recipient_key_id: str
    encapsulation: bytes = Field(description="KEM ciphertext wrapping the content DEK")
    nonce: bytes = Field(min_length=12, max_length=12)
    ciphertext: bytes
    signature: bytes
    signer_key_id: str
    aad_digest: str = Field(description="hex SHA-256 over canonical AAD bytes")
    migrated_from_suite: Optional[MedxCryptoSuite] = None

    model_config = {"arbitrary_types_allowed": True}


class SyncBundleHeader(BaseModel):
    """Header for offline sync bundles — shares envelope semantics (MX-29 hook)."""

    bundle_id: str
    envelope: CryptoEnvelope
    content_type: str = "application/octet-stream"
