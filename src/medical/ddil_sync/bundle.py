"""Signed and encrypted DDIL sync bundles via MX-28 envelopes (MX-29)."""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone
from typing import Tuple

from src.medical.crypto.algorithms import MedxCryptoSuite
from src.medical.crypto.classical_provider import ClassicalCryptoProvider
from src.medical.crypto.envelope import open_envelope, seal_plaintext
from src.medical.crypto.errors import MedxCryptoIntegrityError
from src.medical.crypto.key_management import MedxCryptoKeyRing
from src.medical.crypto.models import SyncBundleHeader
from src.medical.ddil_sync.models import (
    SealedSyncBundle,
    SyncBundleManifest,
    SyncRecord,
)


def _manifest_signing_bytes(manifest: SyncBundleManifest) -> bytes:
    payload = manifest.model_dump(mode="json")
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")


def sign_manifest(
    manifest: SyncBundleManifest,
    *,
    signer_key_id: str,
    key_ring: MedxCryptoKeyRing,
) -> bytes:
    provider = ClassicalCryptoProvider()
    message = _manifest_signing_bytes(manifest)
    secret = key_ring.signing_secret(signer_key_id)
    return provider.sign(message, secret)


def verify_manifest_signature(
    manifest: SyncBundleManifest,
    signature: bytes,
    *,
    signer_key_id: str,
    key_ring: MedxCryptoKeyRing,
) -> None:
    provider = ClassicalCryptoProvider()
    message = _manifest_signing_bytes(manifest)
    public = key_ring.signing_public(signer_key_id)
    if not provider.verify(message, signature, public):
        raise MedxCryptoIntegrityError("sync bundle manifest signature invalid")


def seal_bundle(
    *,
    origin_node_id: str,
    records: list[SyncRecord],
    kem_key_id: str,
    signer_key_id: str,
    key_ring: MedxCryptoKeyRing,
    suite: MedxCryptoSuite = MedxCryptoSuite.CLASSICAL_V1,
) -> SealedSyncBundle:
    bundle_id = f"bundle-{uuid.uuid4().hex}"
    manifest = SyncBundleManifest(
        bundle_id=bundle_id,
        origin_node_id=origin_node_id,
        issued_at=datetime.now(timezone.utc).isoformat(),
        records=records,
    )
    manifest_sig = sign_manifest(manifest, signer_key_id=signer_key_id, key_ring=key_ring)
    plaintext = json.dumps(
        {
            "manifest": manifest.model_dump(mode="json"),
            "manifest_signature": manifest_sig.hex(),
            "signer_key_id": signer_key_id,
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    envelope = seal_plaintext(
        plaintext=plaintext,
        suite=suite,
        recipient_key_id=kem_key_id,
        signer_key_id=signer_key_id,
        key_ring=key_ring,
    )
    header = SyncBundleHeader(bundle_id=bundle_id, envelope=envelope)
    return SealedSyncBundle(
        header=header,
        signer_key_id=signer_key_id,
        manifest_signature=manifest_sig,
    )


def open_bundle(
    sealed: SealedSyncBundle,
    *,
    key_ring: MedxCryptoKeyRing,
) -> Tuple[SyncBundleManifest, bytes]:
    opened = open_envelope(sealed.header.envelope, key_ring=key_ring)
    doc = json.loads(opened.decode("utf-8"))
    manifest = SyncBundleManifest.model_validate(doc["manifest"])
    manifest_sig = bytes.fromhex(str(doc["manifest_signature"]))
    signer_id = str(doc["signer_key_id"])
    verify_manifest_signature(manifest, manifest_sig, signer_key_id=signer_id, key_ring=key_ring)
    if manifest_sig != sealed.manifest_signature:
        raise MedxCryptoIntegrityError("detached manifest signature mismatch")
    digest = hashlib.sha256(_manifest_signing_bytes(manifest)).hexdigest()
    if sealed.header.bundle_id != manifest.bundle_id:
        raise MedxCryptoIntegrityError(f"bundle_id mismatch {digest}")
    return manifest, manifest_sig


def payload_digest(record_payload: dict) -> str:
    raw = json.dumps(record_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()
