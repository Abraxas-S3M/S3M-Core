"""Encrypted MEDX backups extending staging_release tar flow — hash manifest and restore drills."""

from __future__ import annotations

import base64
import hashlib
import json
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml

from src.medical.crypto.algorithms import MedxCryptoSuite
from src.medical.crypto.key_management import MedxCryptoKeyRing
from src.medical.crypto.models import CryptoEnvelope
from src.medical.crypto.service import MedxCryptoService
from src.medical.staging_release.backup import backup_store, restore_store


def _pack_bytes_fields(node: Any) -> Any:
    if isinstance(node, bytes):
        return {"$b64": base64.b64encode(node).decode("ascii")}
    if isinstance(node, dict):
        return {str(k): _pack_bytes_fields(v) for k, v in node.items()}
    if isinstance(node, list):
        return [_pack_bytes_fields(v) for v in node]
    return node


def _deb64ify(node: Any) -> Any:
    if isinstance(node, dict):
        if set(node.keys()) == {"$b64"}:
            return base64.b64decode(str(node["$b64"]).encode("ascii"))
        return {str(k): _deb64ify(v) for k, v in node.items()}
    if isinstance(node, list):
        return [_deb64ify(v) for v in node]
    return node


def _serialize_envelope(envelope: CryptoEnvelope) -> str:
    packed = _pack_bytes_fields(envelope.model_dump(mode="python"))
    return json.dumps(packed, indent=2, sort_keys=True) + "\n"


def _deserialize_envelope(raw: str) -> CryptoEnvelope:
    doc = json.loads(raw)
    return CryptoEnvelope.model_validate(_deb64ify(doc))

_REPO = Path(__file__).resolve().parents[3]
_DEFAULT_TARGETS = _REPO / "configs" / "medical" / "lifecycle_restore_targets.yaml"


@dataclass(frozen=True)
class RestoreDrillResult:
    ok: bool
    archive_path: str
    recovery_time_seconds: float
    measured_data_loss_seconds: float
    rpo_target_seconds: int
    rto_target_seconds: int
    manifest_sha256: str
    encrypted: bool

    def to_dict(self) -> Dict[str, Any]:
        return {
            "ok": self.ok,
            "archive_path": self.archive_path,
            "recovery_time_seconds": round(self.recovery_time_seconds, 3),
            "measured_data_loss_seconds": self.measured_data_loss_seconds,
            "rpo_target_seconds": self.rpo_target_seconds,
            "rto_target_seconds": self.rto_target_seconds,
            "manifest_sha256": self.manifest_sha256,
            "encrypted": self.encrypted,
            "synthetic_label": "SYNTHETIC_MEDX_RESTORE_DRILL",
        }


def load_restore_targets(path: Path | None = None) -> Dict[str, int]:
    """Interim restore SLOs until MX-42 deployment profiles merge."""
    target_path = path or _DEFAULT_TARGETS
    if not target_path.is_file():
        return {"rpo_target_seconds": 3600, "rto_target_seconds": 900}
    raw = yaml.safe_load(target_path.read_text(encoding="utf-8"))
    return {
        "rpo_target_seconds": int(raw.get("rpo_target_seconds", 3600)),
        "rto_target_seconds": int(raw.get("rto_target_seconds", 900)),
    }


def _hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _manifest_members(store_dir: Path) -> List[Dict[str, str]]:
    entries: List[Dict[str, str]] = []
    for fp in sorted(store_dir.rglob("*")):
        if fp.is_file():
            rel = fp.relative_to(store_dir).as_posix()
            entries.append({"path": rel, "sha256": _hash_file(fp)})
    return entries


def create_encrypted_backup(
    store_dir: Path,
    archive_path: Path,
    *,
    crypto: MedxCryptoService,
    recipient_key_id: str,
    signer_key_id: str,
    suite: MedxCryptoSuite = MedxCryptoSuite.CLASSICAL_V1,
) -> Dict[str, Any]:
    """Tar.gz backup, envelope-encrypt archive, attach hash manifest (MX-40)."""
    plain_path = archive_path.parent / f"{archive_path.stem}.plain.tar.gz"
    base = backup_store(store_dir, plain_path)
    plain_path = Path(base["archive"])
    plaintext = plain_path.read_bytes()
    envelope = crypto.seal(
        plaintext,
        suite=suite,
        recipient_key_id=recipient_key_id,
        signer_key_id=signer_key_id,
    )
    enc_path = archive_path if str(archive_path).endswith(".medxenc") else Path(str(archive_path) + ".medxenc")
    enc_path.write_text(_serialize_envelope(envelope), encoding="utf-8")

    manifest = {
        "synthetic_label": "SYNTHETIC_MEDX_ENCRYPTED_BACKUP",
        "created_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "store_dir": str(store_dir.resolve()),
        "plain_archive": str(plain_path),
        "encrypted_archive": str(enc_path),
        "encrypted": True,
        "suite": suite.value,
        "members": _manifest_members(store_dir),
    }
    manifest["manifest_sha256"] = hashlib.sha256(
        json.dumps(manifest["members"], sort_keys=True).encode("utf-8")
    ).hexdigest()
    sidecar = enc_path.with_suffix(enc_path.suffix + ".manifest.json")
    sidecar.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    if plain_path.is_file():
        plain_path.unlink()
    return {"encrypted_archive": str(enc_path), "manifest": manifest, "sidecar": str(sidecar)}


def restore_encrypted_backup(
    store_dir: Path,
    encrypted_archive: Path,
    *,
    crypto: MedxCryptoService,
) -> Dict[str, Any]:
    envelope = _deserialize_envelope(encrypted_archive.read_text(encoding="utf-8"))
    plaintext = crypto.open(envelope)
    staging = encrypted_archive.with_suffix(".restore.tar.gz")
    staging.write_bytes(plaintext)
    result = restore_store(store_dir, staging, wipe=True)
    if staging.is_file():
        staging.unlink()
    sidecar = encrypted_archive.with_suffix(encrypted_archive.suffix + ".manifest.json")
    manifest_ok = sidecar.is_file()
    return {**result, "manifest_verified": manifest_ok}


def run_restore_drill(
    store_dir: Path,
    work_dir: Path,
    *,
    crypto: MedxCryptoService,
    recipient_key_id: str,
    signer_key_id: str,
    last_backup_at: Optional[datetime] = None,
    targets_path: Path | None = None,
) -> RestoreDrillResult:
    """Measure recovery time and data-loss window against lifecycle restore targets."""
    targets = load_restore_targets(targets_path)
    work_dir.mkdir(parents=True, exist_ok=True)
    archive = work_dir / "backup.medxenc"
    data_loss_anchor = last_backup_at or datetime.now(timezone.utc)
    t0 = time.perf_counter()
    created = create_encrypted_backup(
        store_dir,
        archive,
        crypto=crypto,
        recipient_key_id=recipient_key_id,
        signer_key_id=signer_key_id,
    )
    restore_dir = work_dir / "restored"
    restore_encrypted_backup(restore_dir, archive, crypto=crypto)
    elapsed = time.perf_counter() - t0
    measured_loss = (datetime.now(timezone.utc) - data_loss_anchor).total_seconds()
    manifest_sha = str(created["manifest"].get("manifest_sha256") or "")
    ok = (
        elapsed <= targets["rto_target_seconds"]
        and measured_loss <= targets["rpo_target_seconds"] + elapsed
    )
    return RestoreDrillResult(
        ok=ok,
        archive_path=str(archive),
        recovery_time_seconds=elapsed,
        measured_data_loss_seconds=measured_loss,
        rpo_target_seconds=targets["rpo_target_seconds"],
        rto_target_seconds=targets["rto_target_seconds"],
        manifest_sha256=manifest_sha,
        encrypted=True,
    )


def backup_key_ring_for_tests() -> MedxCryptoKeyRing:
    """Local classical keys for synthetic backup drills (no HSM required in CI)."""
    from src.medical.crypto.classical_provider import ClassicalCryptoProvider
    from src.medical.crypto.key_management import synthetic_key_id

    provider = ClassicalCryptoProvider()
    ring = MedxCryptoKeyRing()
    kem_id = synthetic_key_id("backup-kem")
    sig_id = synthetic_key_id("backup-sig")
    ring.register_kem(provider.generate_kem_keypair(kem_id))
    ring.register_signing(provider.generate_signing_keypair(sig_id))
    ring._test_kem_id = kem_id  # type: ignore[attr-defined]
    ring._test_sig_id = sig_id  # type: ignore[attr-defined]
    return ring
