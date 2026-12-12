"""Field-level encryption round trip and tamper detection."""

from __future__ import annotations

import json

import pytest

from src.medical.crypto.field_encryption import decrypt_field, encrypt_field, is_encrypted_field_value
from src.medical.crypto.kms_backends import FakeKmsBackend, reset_customer_managed_backend_cache, set_customer_managed_backend_for_tests


def test_field_encrypt_decrypt_round_trip(classical_key_ring) -> None:
    fake = FakeKmsBackend()
    set_customer_managed_backend_for_tests("fake_kms", fake)
    kem_id = classical_key_ring._test_kem_id  # type: ignore[attr-defined]
    sig_id = classical_key_ring._test_sig_id  # type: ignore[attr-defined]
    plain = '{"synthetic":"genomic-panel","draft":"clinician review required"}'
    blob = encrypt_field(
        plain,
        tenant_id="synthetic-tenant-a",
        store="genomic_lab_report_revision",
        column="payload_json",
        row_id="revision-abc",
        key_ring=classical_key_ring,
        recipient_key_id=kem_id,
        signer_key_id=sig_id,
    )
    assert is_encrypted_field_value(blob)
    assert decrypt_field(blob, key_ring=classical_key_ring) == plain
    reset_customer_managed_backend_cache()


def test_field_tamper_row_binding_rejected(classical_key_ring) -> None:
    fake = FakeKmsBackend()
    set_customer_managed_backend_for_tests("fake_kms", fake)
    kem_id = classical_key_ring._test_kem_id  # type: ignore[attr-defined]
    sig_id = classical_key_ring._test_sig_id  # type: ignore[attr-defined]
    blob = encrypt_field(
        "secret",
        tenant_id="synthetic-tenant-a",
        store="genomic_lab_report_revision",
        column="payload_json",
        row_id="revision-abc",
        key_ring=classical_key_ring,
        recipient_key_id=kem_id,
        signer_key_id=sig_id,
    )
    record = json.loads(blob)
    record["row_id"] = "revision-tampered"
    with pytest.raises(ValueError, match="AAD binding mismatch"):
        decrypt_field(json.dumps(record), key_ring=classical_key_ring)
    reset_customer_managed_backend_cache()
