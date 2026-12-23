"""Machine-readable sovereign nine acquisition manifests."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence

from src.acquisition.sovereign_nine.admission_states import AcquisitionAdmissionState
from src.acquisition.sovereign_nine.catalog import SovereignNineCatalog, SovereignNineModelEntry
from src.acquisition.sovereign_nine.hf_preflight import UpstreamModelPreflight
from src.acquisition.sovereign_nine.r2_inventory import ModelR2Inventory


def _initial_admission_state(
    entry: SovereignNineModelEntry,
    upstream: Optional[UpstreamModelPreflight],
    r2: Optional[ModelR2Inventory],
) -> AcquisitionAdmissionState:
    if entry.integrity_only:
        return AcquisitionAdmissionState.TRANSFER_COMPLETE
    if upstream is None or not upstream.verified:
        return AcquisitionAdmissionState.BLOCKED
    if r2 and r2.object_count > 0 and upstream.layout:
        expected = len(upstream.layout.all_paths)
        if r2.object_count >= expected:
            return AcquisitionAdmissionState.TRANSFER_COMPLETE
        if r2.object_count > 0:
            return AcquisitionAdmissionState.TRANSFER_IN_PROGRESS
    return AcquisitionAdmissionState.READY_FOR_ACQUISITION


@dataclass
class ModelAcquisitionManifest:
    model_id: str
    upstream_repo: str
    source_revision: str
    native_precision: str
    destination_prefix: str
    admission_state: AcquisitionAdmissionState
    weight_shard_count: int
    total_bytes_estimate: int
    layout: Optional[Dict[str, Any]]
    r2_inventory: Optional[Dict[str, Any]] = None
    gated: bool = False
    license: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "model_id": self.model_id,
            "upstream_repo": self.upstream_repo,
            "source_revision": self.source_revision,
            "native_precision": self.native_precision,
            "destination_prefix": self.destination_prefix,
            "admission_state": self.admission_state.value,
            "weight_shard_count": self.weight_shard_count,
            "total_bytes_estimate": self.total_bytes_estimate,
            "layout": self.layout,
            "r2_inventory": self.r2_inventory,
            "gated": self.gated,
            "license": self.license,
        }


@dataclass
class SovereignNineAcquisitionManifest:
    generated_at: str
    catalog_version: int
    models: List[ModelAcquisitionManifest] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "generated_at": self.generated_at,
            "catalog_version": self.catalog_version,
            "models": [m.to_dict() for m in self.models],
        }


def build_acquisition_manifest(
    catalog: SovereignNineCatalog,
    upstream_rows: Sequence[UpstreamModelPreflight],
    r2_rows: Sequence[ModelR2Inventory],
) -> SovereignNineAcquisitionManifest:
    upstream_by_id = {row.model_id: row for row in upstream_rows}
    r2_by_id = {row.model_id: row for row in r2_rows}
    manifests: List[ModelAcquisitionManifest] = []
    for entry in catalog.models:
        upstream = upstream_by_id.get(entry.model_id)
        r2 = r2_by_id.get(entry.model_id)
        state = _initial_admission_state(entry, upstream, r2)
        manifests.append(
            ModelAcquisitionManifest(
                model_id=entry.model_id,
                upstream_repo=entry.upstream_repo,
                source_revision=(upstream.source_revision if upstream else entry.pinned_source_revision),
                native_precision=(
                    upstream.native_precision if upstream and upstream.native_precision else entry.native_precision
                ),
                destination_prefix=entry.destination_prefix,
                admission_state=state,
                weight_shard_count=upstream.weight_shard_count if upstream else 0,
                total_bytes_estimate=upstream.total_selected_bytes if upstream else 0,
                layout=upstream.layout.to_dict() if upstream and upstream.layout else None,
                r2_inventory=r2.to_dict() if r2 else None,
                gated=bool(upstream.gated if upstream else entry.gated),
                license=(upstream.license if upstream else entry.expected_license),
            )
        )
    return SovereignNineAcquisitionManifest(
        generated_at=datetime.now(timezone.utc).isoformat(),
        catalog_version=catalog.version,
        models=manifests,
    )