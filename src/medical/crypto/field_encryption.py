"""Field-level encryption — envelope + AAD binding to store, column, and row identity."""

from __future__ import annotations

import base64
import json
import secrets
from typing import Any, Optional

from src.medical.crypto.algorithms import MedxCryptoSuite
from src.medical.crypto.config import get_medx_crypto_config
from src.medical.crypto.envelope import open_envelope, seal_plaintext
from src.medical.crypto.fips import fips_required_from_config
from src.medical.crypto.key_management import MedxCryptoKeyRing
from src.medical.crypto.kms_backends import backend_for_tenant
from src.medical.crypto.models import CryptoEnvelope
from src.medical.crypto.policy import MedxCryptoPolicy

_FIELD_PREFIX = "medx-field-envelope-v1"
_BIN_FIELDS = ("encapsulation", "nonce", "ciphertext", "signature")


def _envelope_to_json_dict(envelope: CryptoEnvelope) -> dict[str, Any]:
    data = envelope.model_dump()
    data["suite_id"] = envelope.suite_id.value
    if envelope.migrated_from_suite is not None:
        data["migrated_from_suite"] = envelope.migrated_from_suite.value
    for key in _BIN_FIELDS:
        raw = data.get(key)
        if isinstance(raw, (bytes, bytearray)):
            data[key] = base64.b64encode(raw).decode("ascii")
    return data


def _envelope_from_json_dict(data: dict[str, Any]) -> CryptoEnvelope:
    parsed = dict(data)
    parsed["suite_id"] = MedxCryptoSuite(str(parsed["suite_id"]))
    mig = parsed.get("migrated_from_suite")
    if mig:
        parsed["migrated_from_suite"] = MedxCryptoSuite(str(mig))
    for key in _BIN_FIELDS:
        if key in parsed and isinstance(parsed[key], str):
            parsed[key] = base64.b64decode(parsed[key])
    return CryptoEnvelope.model_validate(parsed)


def _field_aad(*, tenant_id: str, store: str, column: str, row_id: str) -> bytes:
    return f"MEDX-FIELD|{tenant_id}|{store}|{column}|{row_id}".encode("utf-8")


def _default_suite() -> MedxCryptoSuite:
    if fips_required_from_config():
        return MedxCryptoSuite.CLASSICAL_FIPS_V1
    return MedxCryptoSuite.CLASSICAL_V1


def encrypt_field(
    plaintext: str,
    *,
    tenant_id: str,
    store: str,
    column: str,
    row_id: str,
    key_ring: MedxCryptoKeyRing,
    recipient_key_id: str,
    signer_key_id: str,
    suite: Optional[MedxCryptoSuite] = None,
    policy: Optional[MedxCryptoPolicy] = None,
    wrap_with_cmk: bool = True,
) -> str:
    """Encrypt a single column value; returned string is safe for SQLite TEXT."""
    active_suite = suite or _default_suite()
    active_policy = policy or MedxCryptoPolicy()
    inner_plain = plaintext.encode("utf-8")
    aad = _field_aad(tenant_id=tenant_id, store=store, column=column, row_id=row_id)
    envelope = seal_plaintext(
        plaintext=inner_plain,
        suite=active_suite,
        recipient_key_id=recipient_key_id,
        signer_key_id=signer_key_id,
        key_ring=key_ring,
        policy=active_policy,
        binding_aad=aad,
    )
    record: dict[str, Any] = {
        "kind": _FIELD_PREFIX,
        "tenant_id": tenant_id,
        "store": store,
        "column": column,
        "row_id": row_id,
        "envelope": _envelope_to_json_dict(envelope),
        "field_aad_b64": base64.b64encode(aad).decode("ascii"),
    }
    if wrap_with_cmk:
        dek = secrets.token_bytes(32)
        cmk, ref = backend_for_tenant(tenant_id)
        wrapped = cmk.wrap_data_key(
            ref.key_id,
            dek,
            context={
                "tenant_id": tenant_id,
                "store": store,
                "column": column,
                "row_id": row_id,
                "kek_version": ref.kek_version,
            },
        )
        record["wrapped_dek_b64"] = base64.b64encode(wrapped).decode("ascii")
        record["kek_version"] = ref.kek_version
    return json.dumps(record, separators=(",", ":"), sort_keys=True)


def decrypt_field(
    ciphertext: str,
    *,
    key_ring: MedxCryptoKeyRing,
    policy: Optional[MedxCryptoPolicy] = None,
) -> str:
    record = json.loads(ciphertext)
    if record.get("kind") != _FIELD_PREFIX:
        raise ValueError("not a MEDX field encryption blob")
    tenant_id = str(record["tenant_id"])
    store = str(record["store"])
    column = str(record["column"])
    row_id = str(record["row_id"])
    expected_aad = _field_aad(tenant_id=tenant_id, store=store, column=column, row_id=row_id)
    stored_aad = base64.b64decode(str(record.get("field_aad_b64") or ""))
    if stored_aad != expected_aad:
        raise ValueError("field AAD binding mismatch — possible ciphertext swap")

    envelope = _envelope_from_json_dict(record["envelope"])
    opened = open_envelope(
        envelope,
        key_ring=key_ring,
        policy=policy or MedxCryptoPolicy(),
        binding_aad=expected_aad,
    )
    return opened.decode("utf-8")


def is_encrypted_field_value(value: Optional[str]) -> bool:
    if not value:
        return False
    try:
        record = json.loads(value)
    except json.JSONDecodeError:
        return False
    return isinstance(record, dict) and record.get("kind") == _FIELD_PREFIX


def tenant_for_field_encryption() -> str:
    return get_medx_crypto_config().default_tenant_id
