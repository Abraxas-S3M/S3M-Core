"""Durable SHA-256 checksum manifests for R2 objects (Cloudflare has no object tagging)."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Mapping, Optional

_MANIFEST_PREFIX = "s3m-core-models/00-manifests/"
_SCHEMA = "sovereign_nine_checksum_manifest/v1"
_APPROVED_BUCKET = "s3m-vault"


@dataclass
class ChecksumObjectRecord:
    destination_key: str
    sha256: str
    size_bytes: int
    trusted_sha256: str = ""
    verified_at: str = ""
    integrity_verified: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "destination_key": self.destination_key,
            "sha256": self.sha256,
            "size_bytes": self.size_bytes,
            "trusted_sha256": self.trusted_sha256,
            "verified_at": self.verified_at,
            "integrity_verified": self.integrity_verified,
        }

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "ChecksumObjectRecord":
        return cls(
            destination_key=str(payload.get("destination_key") or ""),
            sha256=str(payload.get("sha256") or ""),
            size_bytes=int(payload.get("size_bytes") or 0),
            trusted_sha256=str(payload.get("trusted_sha256") or ""),
            verified_at=str(payload.get("verified_at") or ""),
            integrity_verified=bool(payload.get("integrity_verified")),
        )


@dataclass
class ChecksumManifest:
    model_id: str
    source_revision: str
    created_at: str
    updated_at: str
    objects: Dict[str, ChecksumObjectRecord] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "schema": _SCHEMA,
            "model_id": self.model_id,
            "source_revision": self.source_revision,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "objects": {k: v.to_dict() for k, v in sorted(self.objects.items())},
        }

    @classmethod
    def from_dict(cls, doc: Mapping[str, Any]) -> "ChecksumManifest":
        objects: Dict[str, ChecksumObjectRecord] = {}
        raw = doc.get("objects") or {}
        if isinstance(raw, dict):
            for key, row in raw.items():
                if isinstance(row, dict):
                    rec = ChecksumObjectRecord.from_dict(row)
                    objects[str(key)] = rec
        return cls(
            model_id=str(doc.get("model_id") or ""),
            source_revision=str(doc.get("source_revision") or ""),
            created_at=str(doc.get("created_at") or ""),
            updated_at=str(doc.get("updated_at") or ""),
            objects=objects,
        )

    def verified_sha256_for_key(self, destination_key: str) -> str:
        """Return journal-trusted digest when manifest marks INTEGRITY_VERIFIED for the key."""
        row = self.objects.get(destination_key)
        if row is None or not row.integrity_verified or not row.sha256:
            return ""
        return row.sha256.strip().lower()

    def record_integrity_verified(
        self,
        *,
        destination_key: str,
        sha256: str,
        size_bytes: int,
        trusted_sha256: str,
        verified_at: str,
    ) -> None:
        key = destination_key.strip()
        self.objects[key] = ChecksumObjectRecord(
            destination_key=key,
            sha256=sha256.strip().lower(),
            size_bytes=int(size_bytes),
            trusted_sha256=(trusted_sha256 or "").strip().lower(),
            verified_at=verified_at,
            integrity_verified=True,
        )
        self.updated_at = datetime.now(timezone.utc).isoformat()

    def save(self, path: Path) -> None:
        """Atomically persist manifest so operator crashes cannot leave a torn JSON file."""
        path.parent.mkdir(parents=True, exist_ok=True)
        self.updated_at = datetime.now(timezone.utc).isoformat()
        payload = json.dumps(self.to_dict(), indent=2, sort_keys=True) + "\n"
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(payload, encoding="utf-8")
        os.replace(tmp, path)

    @classmethod
    def load(cls, path: Path) -> "ChecksumManifest":
        return cls.from_dict(json.loads(path.read_text(encoding="utf-8")))

    @classmethod
    def create(cls, *, model_id: str, source_revision: str) -> "ChecksumManifest":
        now = datetime.now(timezone.utc).isoformat()
        return cls(model_id=model_id, source_revision=source_revision, created_at=now, updated_at=now)


def manifest_object_key(model_id: str) -> str:
    safe = model_id.strip().replace("/", "_")
    return f"{_MANIFEST_PREFIX}checksums-{safe}.json"


def validate_manifest_remote_key(*, bucket_name: str, remote_key: str) -> str:
    bucket = (bucket_name or "").strip()
    if bucket != _APPROVED_BUCKET:
        raise ValueError(f"checksum manifest bucket must be {_APPROVED_BUCKET!r}, got {bucket!r}")
    key = remote_key.strip().lstrip("/")
    if not key.startswith(_MANIFEST_PREFIX) or not key.endswith(".json"):
        raise ValueError(f"checksum manifest key must live under {_MANIFEST_PREFIX}: {key!r}")
    return key


def load_manifest_from_connector(connector: Any, *, model_id: str) -> Optional["ChecksumManifest"]:
    """Load checksum manifest from R2 when present."""
    key = manifest_object_key(model_id)
    try:
        if not connector.file_exists(key):
            return None
        doc = connector.get_json(key)
        return ChecksumManifest.from_dict(doc)
    except (FileNotFoundError, json.JSONDecodeError, KeyError, TypeError, ValueError):
        return None


def persist_manifest(
    manifest: ChecksumManifest,
    *,
    local_path: Path,
    connector: Optional[Any] = None,
) -> None:
    """Write manifest durably to disk and optionally mirror to R2 manifests prefix."""
    manifest.save(local_path)
    if connector is None:
        return
    remote_key = validate_manifest_remote_key(
        bucket_name=connector.bucket_name,
        remote_key=manifest_object_key(manifest.model_id),
    )
    connector.upload_json(remote_key, manifest.to_dict())