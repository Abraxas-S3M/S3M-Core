"""Read-only Cloudflare R2 inventory for sovereign nine quarantine prefixes."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Protocol, Sequence

from src.acquisition.sovereign_nine.catalog import SovereignNineCatalog, SovereignNineModelEntry
from src.acquisition.sovereign_nine.hf_preflight import UpstreamModelPreflight


class R2KeyLister(Protocol):
    def list_keys(self, prefix: str) -> Sequence[str]:
        ...

    def get_file_size(self, key: str) -> int:
        ...

    def get_file_sha256(self, key: str) -> Optional[str]:
        ...


@dataclass
class R2ObjectSummary:
    key: str
    size_bytes: int
    sha256_metadata: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "key": self.key,
            "size_bytes": self.size_bytes,
            "sha256_metadata": self.sha256_metadata,
        }


@dataclass
class ModelR2Inventory:
    model_id: str
    prefix: str
    object_count: int
    total_bytes: int
    objects: List[R2ObjectSummary] = field(default_factory=list)
    reusable_paths: List[str] = field(default_factory=list)
    missing_transfer_bytes: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "model_id": self.model_id,
            "prefix": self.prefix,
            "object_count": self.object_count,
            "total_bytes": self.total_bytes,
            "objects": [o.to_dict() for o in self.objects],
            "reusable_paths": list(self.reusable_paths),
            "missing_transfer_bytes": self.missing_transfer_bytes,
        }


def inventory_model_prefix(
    entry: SovereignNineModelEntry,
    lister: R2KeyLister,
    *,
    upstream: Optional[UpstreamModelPreflight] = None,
) -> ModelR2Inventory:
    prefix = entry.destination_prefix
    keys = [k for k in lister.list_keys(prefix) if k and not k.endswith("/")]
    objects: List[R2ObjectSummary] = []
    total = 0
    for key in keys:
        size = int(lister.get_file_size(key))
        sha = lister.get_file_sha256(key) or ""
        objects.append(R2ObjectSummary(key=key, size_bytes=size, sha256_metadata=sha))
        total += size

    reusable: List[str] = []
    missing_bytes = 0
    if upstream and upstream.layout and entry.requires_hf_download:
        expected_remote = {f"{prefix.rstrip('/')}/{rel}" for rel in upstream.layout.all_paths}
        present = set(keys)
        reusable = sorted(present & expected_remote)
        for rel in upstream.layout.all_paths:
            remote = f"{prefix.rstrip('/')}/{rel}"
            if remote not in present:
                # size estimate from upstream totals is per-file unknown here; defer to manifest
                missing_bytes += 1

    return ModelR2Inventory(
        model_id=entry.model_id,
        prefix=prefix,
        object_count=len(objects),
        total_bytes=total,
        objects=objects,
        reusable_paths=reusable,
        missing_transfer_bytes=missing_bytes,
    )


def inventory_catalog(
    catalog: SovereignNineCatalog,
    lister: R2KeyLister,
    upstream_rows: Sequence[UpstreamModelPreflight],
) -> List[ModelR2Inventory]:
    upstream_by_id = {row.model_id: row for row in upstream_rows}
    rows: List[ModelR2Inventory] = []
    for entry in catalog.models:
        if entry.integrity_only:
            continue
        rows.append(inventory_model_prefix(entry, lister, upstream=upstream_by_id.get(entry.model_id)))
    return rows