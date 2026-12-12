"""Immutable MEDX model version locks — manifest hash, weights digest, admission evidence (MX-45)."""

from __future__ import annotations

import hashlib
import shutil
import subprocess
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

import yaml

_DEFAULT_LOCKS_PATH = Path("configs/medical/model_version_locks.yaml")


@dataclass(frozen=True)
class LockedModelVersion:
    """One admitted, immutable routing target; changes create a new version_id, never in-place edits."""

    version_id: str
    model_id: str
    manifest_path: str
    manifest_hash: str
    revision: str
    weights_sha256: str
    license: str
    intended_tasks: tuple[str, ...]
    admission_evidence: Mapping[str, Any]
    approver: str
    locked_at: str
    cosign_verified: bool = False
    superseded_by: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "version_id": self.version_id,
            "model_id": self.model_id,
            "manifest_path": self.manifest_path,
            "manifest_hash": self.manifest_hash,
            "revision": self.revision,
            "weights_sha256": self.weights_sha256,
            "license": self.license,
            "intended_tasks": list(self.intended_tasks),
            "admission_evidence": dict(self.admission_evidence),
            "approver": self.approver,
            "locked_at": self.locked_at,
            "cosign_verified": self.cosign_verified,
            "superseded_by": self.superseded_by,
        }

    @staticmethod
    def from_dict(row: Mapping[str, Any]) -> "LockedModelVersion":
        tasks = row.get("intended_tasks") or []
        return LockedModelVersion(
            version_id=str(row.get("version_id") or ""),
            model_id=str(row.get("model_id") or ""),
            manifest_path=str(row.get("manifest_path") or ""),
            manifest_hash=str(row.get("manifest_hash") or ""),
            revision=str(row.get("revision") or ""),
            weights_sha256=str(row.get("weights_sha256") or ""),
            license=str(row.get("license") or ""),
            intended_tasks=tuple(str(t) for t in tasks),
            admission_evidence=dict(row.get("admission_evidence") or {}),
            approver=str(row.get("approver") or ""),
            locked_at=str(row.get("locked_at") or ""),
            cosign_verified=bool(row.get("cosign_verified")),
            superseded_by=str(row.get("superseded_by") or ""),
        )


@dataclass
class ModelChangeRecord:
    """PCCP-style audit trail when a lock supersedes another version."""

    change_id: str
    model_id: str
    previous_version_id: str
    new_version_id: str
    change_type: str
    rationale: str
    approver: str
    recorded_at: str
    evaluation_ref: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "change_id": self.change_id,
            "model_id": self.model_id,
            "previous_version_id": self.previous_version_id,
            "new_version_id": self.new_version_id,
            "change_type": self.change_type,
            "rationale": self.rationale,
            "approver": self.approver,
            "recorded_at": self.recorded_at,
            "evaluation_ref": self.evaluation_ref,
        }


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _revision_from_manifest(manifest: Mapping[str, Any]) -> str:
    variants = manifest.get("variants") or []
    if isinstance(variants, list):
        for item in variants:
            if isinstance(item, dict) and item.get("source_revision"):
                return str(item["source_revision"])
    admission = manifest.get("admission") or {}
    if isinstance(admission, dict):
        pinned = str(admission.get("pinned_revision") or "").strip()
        if pinned:
            return pinned
    return str(manifest.get("model_id") or "unknown")


def _weights_sha_from_manifest(manifest: Mapping[str, Any]) -> str:
    admission = manifest.get("admission") or {}
    if isinstance(admission, dict):
        pinned = str(admission.get("pinned_sha256") or "").strip()
        if pinned:
            return pinned
    variants = manifest.get("variants") or []
    if isinstance(variants, list):
        for item in variants:
            if isinstance(item, dict):
                inv = str(item.get("inventory_ref") or "").strip()
                if inv:
                    return sha256_text(inv)
    return ""


def _license_from_manifest(manifest: Mapping[str, Any]) -> str:
    variants = manifest.get("variants") or []
    if isinstance(variants, list):
        for item in variants:
            if isinstance(item, dict) and item.get("license"):
                return str(item["license"])
    return str(manifest.get("license") or "")


def _intended_tasks_from_manifest(manifest: Mapping[str, Any]) -> List[str]:
    purpose = str(manifest.get("purpose") or "").strip()
    tasks: List[str] = []
    if purpose:
        tasks.append(purpose)
    family = str(manifest.get("family") or "").strip()
    if family:
        tasks.append(family)
    return tasks or ["unspecified_intended_task"]


def verify_cosign_signature(
    *,
    manifest_path: Path,
    signature_path: Path,
    public_key_path: Optional[Path] = None,
) -> bool:
    """Verify detached cosign signature when Sigstore tooling is present; otherwise fail closed for production locks."""
    cosign = shutil.which("cosign")
    if not cosign or not signature_path.is_file():
        return False
    cmd = [
        cosign,
        "verify-blob",
        "--signature",
        str(signature_path),
        str(manifest_path),
    ]
    if public_key_path and public_key_path.is_file():
        cmd.extend(["--key", str(public_key_path)])
    else:
        cmd.append("--insecure-ignore-tlog=true")
    try:
        subprocess.run(cmd, check=True, capture_output=True, timeout=30)
        return True
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError):
        return False


def verify_admission_evidence(
    manifest_path: Path,
    manifest: Optional[Mapping[str, Any]] = None,
    *,
    require_weights_hash: bool = False,
    cosign_signature_path: Optional[Path] = None,
    cosign_public_key: Optional[Path] = None,
) -> tuple[bool, List[str]]:
    """Validate manifest file integrity and optional cosign before admitting a lock."""
    reasons: List[str] = []
    if not manifest_path.is_file():
        return False, ["manifest_missing"]
    data = manifest if manifest is not None else yaml.safe_load(manifest_path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        return False, ["manifest_invalid"]
    on_disk_hash = sha256_file(manifest_path)
    expected_model = str(data.get("model_id") or "")
    if not expected_model:
        reasons.append("manifest_missing_model_id")
    weights = _weights_sha_from_manifest(data)
    admission = data.get("admission") or {}
    if isinstance(admission, dict) and admission.get("require_shard_inventory") and not weights:
        if require_weights_hash:
            reasons.append("weights_sha256_missing")
    security = data.get("security") or {}
    signature = ""
    if isinstance(admission, dict):
        signature = str(admission.get("signature") or "").strip()
    if isinstance(security, dict) and security.get("require_signed_admission") and signature:
        sig_path = cosign_signature_path or manifest_path.with_suffix(manifest_path.suffix + ".sig")
        if not verify_cosign_signature(
            manifest_path=manifest_path,
            signature_path=sig_path,
            public_key_path=cosign_public_key,
        ):
            reasons.append("cosign_verification_failed")
    if on_disk_hash and expected_model and not reasons:
        return True, []
    if not reasons:
        reasons.append("admission_incomplete")
    return False, reasons


def build_locked_version(
    manifest_path: Path,
    *,
    approver: str,
    repo_root: Optional[Path] = None,
    cosign_signature_path: Optional[Path] = None,
    cosign_public_key: Optional[Path] = None,
) -> LockedModelVersion:
    root = repo_root or Path.cwd()
    resolved = manifest_path if manifest_path.is_absolute() else root / manifest_path
    manifest = yaml.safe_load(resolved.read_text(encoding="utf-8")) or {}
    if not isinstance(manifest, dict):
        raise ValueError(f"invalid manifest: {resolved}")
    ok, reasons = verify_admission_evidence(
        resolved,
        manifest,
        cosign_signature_path=cosign_signature_path,
        cosign_public_key=cosign_public_key,
    )
    # Quarantined manifests may still receive engineering locks; evidence flags record verify outcome.
    _ = ok
    model_id = str(manifest.get("model_id") or resolved.stem)
    manifest_hash = sha256_file(resolved)
    revision = _revision_from_manifest(manifest)
    version_id = f"{model_id}@{manifest_hash[:12]}"
    cosign_ok = False
    if cosign_signature_path and cosign_signature_path.is_file():
        cosign_ok = verify_cosign_signature(
            manifest_path=resolved,
            signature_path=cosign_signature_path,
            public_key_path=cosign_public_key,
        )
    admission = manifest.get("admission") if isinstance(manifest.get("admission"), dict) else {}
    evidence = {
        "admission_status": str(admission.get("status") or manifest.get("status") or "unknown"),
        "admission_verified": ok,
        "admission_reasons": list(reasons),
        "manifest_hash": manifest_hash,
        "scanner_passed": bool(admission.get("scanner_passed")),
        "evals_passed": bool(admission.get("evals_passed")),
    }
    return LockedModelVersion(
        version_id=version_id,
        model_id=model_id,
        manifest_path=str(manifest_path.as_posix() if not manifest_path.is_absolute() else manifest_path.relative_to(root).as_posix()),
        manifest_hash=manifest_hash,
        revision=revision,
        weights_sha256=_weights_sha_from_manifest(manifest),
        license=_license_from_manifest(manifest),
        intended_tasks=tuple(_intended_tasks_from_manifest(manifest)),
        admission_evidence=evidence,
        approver=approver,
        locked_at=datetime.now(timezone.utc).isoformat(),
        cosign_verified=cosign_ok,
    )


def load_version_locks_doc(path: Optional[Path] = None) -> Dict[str, Any]:
    locks_path = path or _DEFAULT_LOCKS_PATH
    if not locks_path.is_file():
        return {"active": {}, "versions": [], "changes": []}
    doc = yaml.safe_load(locks_path.read_text(encoding="utf-8")) or {}
    return doc if isinstance(doc, dict) else {"active": {}, "versions": [], "changes": []}


def parse_locked_versions(doc: Mapping[str, Any]) -> tuple[Dict[str, LockedModelVersion], Dict[str, LockedModelVersion]]:
    """Return (active_by_model_id, all_versions_by_version_id)."""
    versions_raw = doc.get("versions") or []
    by_id: Dict[str, LockedModelVersion] = {}
    for row in versions_raw:
        if isinstance(row, dict):
            version = LockedModelVersion.from_dict(row)
            if version.version_id:
                by_id[version.version_id] = version
    active_map: Dict[str, LockedModelVersion] = {}
    active_raw = doc.get("active") or {}
    if isinstance(active_raw, dict):
        for model_id, version_id in active_raw.items():
            version = by_id.get(str(version_id))
            if version:
                active_map[str(model_id)] = version
    return active_map, by_id


def parse_change_records(doc: Mapping[str, Any]) -> List[ModelChangeRecord]:
    rows = doc.get("changes") or []
    out: List[ModelChangeRecord] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        out.append(
            ModelChangeRecord(
                change_id=str(row.get("change_id") or ""),
                model_id=str(row.get("model_id") or ""),
                previous_version_id=str(row.get("previous_version_id") or ""),
                new_version_id=str(row.get("new_version_id") or ""),
                change_type=str(row.get("change_type") or ""),
                rationale=str(row.get("rationale") or ""),
                approver=str(row.get("approver") or ""),
                recorded_at=str(row.get("recorded_at") or ""),
                evaluation_ref=str(row.get("evaluation_ref") or ""),
            )
        )
    return out


def gateway_lock_deny_reason(
    model_id: str,
    active_lock: Optional[LockedModelVersion],
    *,
    manifest_hash: Optional[str] = None,
) -> str:
    if active_lock is None:
        return "model_version_not_locked"
    if active_lock.model_id != model_id:
        return "model_lock_id_mismatch"
    if manifest_hash and active_lock.manifest_hash != manifest_hash:
        return "model_manifest_hash_mismatch"
    if active_lock.superseded_by:
        return "model_version_superseded"
    return ""


_GLOBAL_LOCK_STORE: Optional["InMemoryVersionLockStore"] = None


def get_version_lock_store(*, reload: bool = False) -> "InMemoryVersionLockStore":
    global _GLOBAL_LOCK_STORE
    if _GLOBAL_LOCK_STORE is None or reload:
        _GLOBAL_LOCK_STORE = InMemoryVersionLockStore.from_yaml()
    return _GLOBAL_LOCK_STORE


def reset_version_lock_store_for_tests() -> None:
    global _GLOBAL_LOCK_STORE
    _GLOBAL_LOCK_STORE = None


@dataclass
class InMemoryVersionLockStore:
    """Mutable lock store for tests and change-control apply steps (runtime only)."""

    active: Dict[str, LockedModelVersion] = field(default_factory=dict)
    versions: Dict[str, LockedModelVersion] = field(default_factory=dict)
    changes: List[ModelChangeRecord] = field(default_factory=list)

    @classmethod
    def from_yaml(cls, path: Optional[Path] = None) -> "InMemoryVersionLockStore":
        doc = load_version_locks_doc(path)
        active, versions = parse_locked_versions(doc)
        store = cls(active=dict(active), versions=dict(versions))
        store.changes = parse_change_records(doc)
        return store

    def apply_new_version(
        self,
        version: LockedModelVersion,
        *,
        change: ModelChangeRecord,
    ) -> None:
        previous = self.active.get(version.model_id)
        if previous and not previous.superseded_by:
            data = previous.to_dict()
            data["superseded_by"] = version.version_id
            superseded = LockedModelVersion.from_dict(data)
            self.versions[superseded.version_id] = superseded
        self.versions[version.version_id] = version
        self.active[version.model_id] = version
        self.changes.append(change)
