"""MEDX model and upstream-source registry (catalog + admission manifests)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml

from src.medical.config import list_catalog_models, list_source_repos, load_engines_config
from src.medical.model_version_lock import (
    LockedModelVersion,
    ModelChangeRecord,
    InMemoryVersionLockStore,
    gateway_lock_deny_reason,
    get_version_lock_store,
    sha256_file,
)


@dataclass
class ModelRegistryEntry:
    model_id: str
    upstream_repo: str
    hub: str
    license: str
    gated_access: bool
    r2_prefix: str
    status: str
    revision: str
    inference_enabled: bool
    audited: bool
    existing_r2_prefix: str = ""
    manifest_path: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "model_id": self.model_id,
            "upstream_repo": self.upstream_repo,
            "hub": self.hub,
            "license": self.license,
            "gated_access": self.gated_access,
            "r2_prefix": self.r2_prefix or self.existing_r2_prefix,
            "status": self.status,
            "revision": self.revision,
            "inference_enabled": self.inference_enabled,
            "audited": self.audited,
            "manifest_path": self.manifest_path,
            "reference_only": bool(self.existing_r2_prefix and not self.r2_prefix),
        }


@dataclass
class SourceAdapterEntry:
    name: str
    url: str
    target: str
    purpose: str
    upstream_commit: str
    license_review: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "url": self.url,
            "target": self.target,
            "purpose": self.purpose,
            "upstream_commit": self.upstream_commit,
            "license_review": self.license_review,
        }


@dataclass
class MedxModelRegistry:
    entries: List[ModelRegistryEntry] = field(default_factory=list)
    source_adapters: List[SourceAdapterEntry] = field(default_factory=list)
    active_locks: Dict[str, LockedModelVersion] = field(default_factory=dict)
    version_history: Dict[str, LockedModelVersion] = field(default_factory=dict)
    change_records: List[ModelChangeRecord] = field(default_factory=list)
    _lock_store: Optional[InMemoryVersionLockStore] = field(default=None, repr=False, compare=False)

    @classmethod
    def from_config(cls, repo_root: Optional[Path] = None) -> "MedxModelRegistry":
        _ = repo_root  # reserved for alternate config roots in isolated test fixtures
        engines = load_engines_config()
        manifest_by_id = {
            str(e.get("engine_id")): str(e.get("manifest") or "")
            for e in (engines.get("engines") or [])
            if isinstance(e, dict)
        }
        models: List[ModelRegistryEntry] = []
        for row in list_catalog_models():
            mid = str(row.get("id") or "")
            models.append(
                ModelRegistryEntry(
                    model_id=mid,
                    upstream_repo=str(row.get("upstream_repo") or ""),
                    hub=str(row.get("hub") or ""),
                    license=str(row.get("license") or ""),
                    gated_access=bool(row.get("gated_access")),
                    r2_prefix=str(row.get("r2_prefix") or ""),
                    status=str(row.get("status") or "unknown"),
                    revision=str(row.get("revision") or ""),
                    inference_enabled=bool(row.get("inference_enabled")),
                    audited=bool(row.get("audited")),
                    existing_r2_prefix=str(row.get("existing_r2_prefix") or ""),
                    manifest_path=str(manifest_by_id.get(mid) or ""),
                )
            )
        adapters = [
            SourceAdapterEntry(
                name=str(r.get("name") or ""),
                url=str(r.get("url") or ""),
                target=str(r.get("target") or ""),
                purpose=str(r.get("purpose") or ""),
                upstream_commit=str(r.get("upstream_commit") or ""),
                license_review=str(r.get("license_review") or "pending"),
            )
            for r in list_source_repos()
        ]
        lock_store = get_version_lock_store()
        return cls(
            entries=models,
            source_adapters=adapters,
            active_locks=dict(lock_store.active),
            version_history=dict(lock_store.versions),
            change_records=list(lock_store.changes),
            _lock_store=lock_store,
        )

    def get_locked_version(self, model_id: str) -> Optional[LockedModelVersion]:
        if self._lock_store is not None:
            return self._lock_store.active.get(model_id)
        return self.active_locks.get(model_id)

    def gateway_lock_deny(self, model_id: str, *, repo_root: Optional[Path] = None) -> str:
        """Return non-empty reason when the gateway must not route to this model_id."""
        entry = self.get(model_id)
        if entry is None:
            # Provider-local model aliases in gateway policy tests are not catalog engines.
            return ""
        lock = self.get_locked_version(model_id)
        manifest_hash = ""
        if entry.manifest_path:
            root = repo_root or Path.cwd()
            manifest = root / entry.manifest_path
            if manifest.is_file():
                manifest_hash = sha256_file(manifest)
        return gateway_lock_deny_reason(model_id, lock, manifest_hash=manifest_hash or None)

    def list_locked_versions(self) -> List[Dict[str, Any]]:
        locks = self._lock_store.active if self._lock_store is not None else self.active_locks
        return [lock.to_dict() for lock in locks.values()]

    def apply_locked_version(
        self,
        version: LockedModelVersion,
        change: ModelChangeRecord,
    ) -> None:
        if self._lock_store is None:
            raise RuntimeError("registry lock store unavailable")
        self._lock_store.apply_new_version(version, change=change)
        self.active_locks = dict(self._lock_store.active)
        self.version_history = dict(self._lock_store.versions)
        self.change_records = list(self._lock_store.changes)

    def get(self, model_id: str) -> Optional[ModelRegistryEntry]:
        for entry in self.entries:
            if entry.model_id == model_id:
                return entry
        return None

    def summary(self) -> Dict[str, Any]:
        return {
            "models": [e.to_dict() for e in self.entries],
            "source_adapters": [a.to_dict() for a in self.source_adapters],
            "inference_any_enabled": any(e.inference_enabled for e in self.entries),
            "locked_models": self.list_locked_versions(),
            "change_records": [c.to_dict() for c in self.change_records],
        }


def load_model_manifest(manifest_path: str) -> Dict[str, Any]:
    path = Path(manifest_path)
    if not path.is_file():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return data if isinstance(data, dict) else {}
