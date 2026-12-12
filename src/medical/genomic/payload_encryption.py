"""Field encryption pilot for genomic_lab_report_revision.payload_json (MX-40)."""

from __future__ import annotations

import sqlite3
from typing import Optional

from src.medical.crypto.config import field_encryption_enabled, get_medx_crypto_config
from src.medical.crypto.field_encryption import (
    decrypt_field,
    encrypt_field,
    is_encrypted_field_value,
)
from src.medical.crypto.migration import rewrap_wrapped_data_key
from src.medical.genomic.crypto_keys import genomic_field_key_ids, get_genomic_field_key_ring

_STORE = "genomic_lab_report_revision"
_COLUMN = "payload_json"


def tenant_id_for_patient(patient_id: str) -> str:
    # Demo mapping — production uses identity binding (MX-42 profiles).
    _ = patient_id
    return get_medx_crypto_config().default_tenant_id


def maybe_encrypt_payload(
    plaintext_json: str,
    *,
    revision_id: str,
    tenant_id: str,
) -> str:
    if not field_encryption_enabled(_STORE, tenant_id):
        return plaintext_json
    kem_id, sig_id = genomic_field_key_ids()
    return encrypt_field(
        plaintext_json,
        tenant_id=tenant_id,
        store=_STORE,
        column=_COLUMN,
        row_id=revision_id,
        key_ring=get_genomic_field_key_ring(),
        recipient_key_id=kem_id,
        signer_key_id=sig_id,
        wrap_with_cmk=True,
    )


def maybe_decrypt_payload(stored: str) -> str:
    if not is_encrypted_field_value(stored):
        return stored
    return decrypt_field(stored, key_ring=get_genomic_field_key_ring())


def migrate_genomic_payload_fields(conn: sqlite3.Connection, *, tenant_id: str) -> int:
    """One-shot migration from plaintext payload_json to encrypted blobs."""
    if not field_encryption_enabled(_STORE, tenant_id):
        return 0
    rows = conn.execute(
        "SELECT revision_id, payload_json FROM genomic_lab_report_revision;"
    ).fetchall()
    updated = 0
    for row in rows:
        raw = str(row["payload_json"])
        if is_encrypted_field_value(raw):
            continue
        revision_id = str(row["revision_id"])
        enc = maybe_encrypt_payload(raw, revision_id=revision_id, tenant_id=tenant_id)
        conn.execute(
            "UPDATE genomic_lab_report_revision SET payload_json=? WHERE revision_id=?;",
            (enc, revision_id),
        )
        updated += 1
    if updated:
        conn.commit()
    return updated


def rewrap_genomic_field_deks(
    conn: sqlite3.Connection,
    *,
    tenant_id: str,
    prior_kek_version: str,
    target_kek_version: str,
) -> int:
    rows = conn.execute(
        "SELECT revision_id, payload_json FROM genomic_lab_report_revision;"
    ).fetchall()
    changed = 0
    import base64
    import json

    for row in rows:
        raw = str(row["payload_json"])
        if not is_encrypted_field_value(raw):
            continue
        record = json.loads(raw)
        wrapped_b64 = record.get("wrapped_dek_b64")
        if not wrapped_b64:
            continue
        wrapped = base64.b64decode(str(wrapped_b64))
        revision_id = str(row["revision_id"])
        new_wrapped, version = rewrap_wrapped_data_key(
            tenant_id=tenant_id,
            wrapped_dek=wrapped,
            prior_kek_version=prior_kek_version,
            context={
                "tenant_id": tenant_id,
                "store": _STORE,
                "column": _COLUMN,
                "row_id": revision_id,
                "target_kek_version": target_kek_version,
            },
        )
        record["wrapped_dek_b64"] = base64.b64encode(new_wrapped).decode("ascii")
        record["kek_version"] = version
        conn.execute(
            "UPDATE genomic_lab_report_revision SET payload_json=? WHERE revision_id=?;",
            (json.dumps(record, separators=(",", ":"), sort_keys=True), revision_id),
        )
        changed += 1
    if changed:
        conn.commit()
    return changed