"""Re-encryption jobs to migrate MEDX envelopes between crypto suites."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from src.medical.crypto.algorithms import MedxCryptoSuite
from src.medical.crypto.envelope import open_envelope, seal_plaintext
from src.medical.crypto.key_management import MedxCryptoKeyRing
from src.medical.crypto.models import CryptoEnvelope
import src.medical.crypto.kms_backends as kms_backends
from src.medical.crypto.policy import MedxCryptoPolicy
from src.medical.platform_hooks import append_audit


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


def rewrap_wrapped_data_key(
    *,
    tenant_id: str,
    wrapped_dek: bytes,
    prior_kek_version: str,
    context: dict,
) -> tuple[bytes, str]:
    """Rotate customer-managed KEK — re-wrap DEK without touching ciphertext at rest."""
    cmk, ref = kms_backends.backend_for_tenant(tenant_id)
    try:
        unwrap_context = {
            k: v
            for k, v in context.items()
            if k not in ("target_kek_version", "kek_version")
        }
        unwrap_context["kek_version"] = prior_kek_version
        plaintext_dek = cmk.unwrap_data_key(
            ref.key_id,
            wrapped_dek,
            context=unwrap_context,
        )
    except Exception as exc:
        append_audit(
            "crypto",
            "cmk_rewrap_unwrap_failure",
            {"tenant_id": tenant_id, "prior_kek_version": prior_kek_version, "error": str(exc)},
        )
        raise
    new_version = str(context.get("target_kek_version") or ref.kek_version)
    wrap_context = {
        k: v for k, v in context.items() if k not in ("target_kek_version", "kek_version")
    }
    wrap_context["kek_version"] = new_version
    try:
        rewrapped = cmk.wrap_data_key(
            ref.key_id,
            plaintext_dek,
            context=wrap_context,
        )
    except Exception as exc:
        append_audit(
            "crypto",
            "cmk_rewrap_wrap_failure",
            {"tenant_id": tenant_id, "kek_version": new_version, "error": str(exc)},
        )
        raise
    append_audit(
        "crypto",
        "cmk_rewrap_success",
        {
            "tenant_id": tenant_id,
            "prior_kek_version": prior_kek_version,
            "kek_version": new_version,
        },
    )
    return rewrapped, new_version
