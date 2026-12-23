"""Read-only Hugging Face upstream verification for Sovereign Nine models."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Protocol, Sequence

from src.acquisition.sovereign_nine.catalog import SovereignNineCatalog, SovereignNineModelEntry
from src.acquisition.sovereign_nine.checkpoint_layout import (
    CheckpointLayout,
    load_index_blob,
    select_checkpoint_layout,
)

_INDEX_SUFFIXES = (
    "model.safetensors.index.json",
    "pytorch_model.bin.index.json",
    "model.safetensors.index.fp8.json",
)


class HfClient(Protocol):
    def repo_info(self, repo_id: str, *, repo_type: str = "model", revision: Optional[str] = None) -> Any:
        ...

    def get_paths_info(self, repo_id: str, paths: Sequence[str], *, repo_type: str = "model", revision: Optional[str] = None) -> Sequence[Any]:
        ...

    def hf_hub_download(
        self,
        repo_id: str,
        filename: str,
        *,
        repo_type: str = "model",
        revision: Optional[str] = None,
    ) -> str:
        ...


@dataclass
class UpstreamModelPreflight:
    model_id: str
    upstream_repo: str
    source_revision: str
    license: str
    gated: bool
    native_precision: str
    layout: Optional[CheckpointLayout]
    weight_shard_count: int
    weight_bytes: int
    supporting_file_count: int
    supporting_bytes: int
    total_selected_bytes: int
    verified: bool
    duplicate_layouts: List[str] = field(default_factory=list)
    layout_selection_notes: List[str] = field(default_factory=list)
    reasons: List[str] = field(default_factory=list)
    skip_upstream_weight_enumeration: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "model_id": self.model_id,
            "upstream_repo": self.upstream_repo,
            "source_revision": self.source_revision,
            "license": self.license,
            "gated": self.gated,
            "native_precision": self.native_precision,
            "layout": self.layout.to_dict() if self.layout else None,
            "weight_shard_count": self.weight_shard_count,
            "weight_bytes": self.weight_bytes,
            "supporting_file_count": self.supporting_file_count,
            "supporting_bytes": self.supporting_bytes,
            "total_selected_bytes": self.total_selected_bytes,
            "duplicate_layouts": list(self.duplicate_layouts),
            "layout_selection_notes": list(self.layout_selection_notes),
            "verified": self.verified,
            "reasons": list(self.reasons),
            "skip_upstream_weight_enumeration": self.skip_upstream_weight_enumeration,
        }


def _sibling_names(siblings: Sequence[Any]) -> List[str]:
    return [str(getattr(row, "rfilename", "") or "") for row in siblings]


def _fetch_index_blobs(
    entry: SovereignNineModelEntry,
    client: HfClient,
    names: Sequence[str],
    revision: Optional[str],
) -> Dict[str, Dict[str, Any]]:
    blobs: Dict[str, Dict[str, Any]] = {}
    for index_name in names:
        if not any(index_name.endswith(suffix) for suffix in _INDEX_SUFFIXES):
            continue
        try:
            local_path = client.hf_hub_download(
                entry.upstream_repo,
                index_name,
                repo_type="model",
                revision=revision,
            )
            raw = open(local_path, encoding="utf-8").read()
            blobs[index_name] = load_index_blob(raw)
        except Exception:
            continue
    return blobs


def preflight_upstream_model(
    entry: SovereignNineModelEntry,
    client: HfClient,
) -> UpstreamModelPreflight:
    if entry.integrity_only:
        return UpstreamModelPreflight(
            model_id=entry.model_id,
            upstream_repo=entry.upstream_repo,
            source_revision=entry.pinned_source_revision,
            license=entry.expected_license,
            gated=entry.gated,
            native_precision=entry.native_precision,
            layout=None,
            weight_shard_count=0,
            weight_bytes=0,
            supporting_file_count=0,
            supporting_bytes=0,
            total_selected_bytes=0,
            verified=True,
            reasons=[],
            skip_upstream_weight_enumeration=True,
        )

    reasons: List[str] = []
    revision = entry.pinned_source_revision or None
    try:
        info = client.repo_info(entry.upstream_repo, repo_type="model", revision=revision)
    except Exception as exc:
        return UpstreamModelPreflight(
            model_id=entry.model_id,
            upstream_repo=entry.upstream_repo,
            source_revision="",
            license="",
            gated=entry.gated,
            native_precision=entry.native_precision,
            layout=None,
            weight_shard_count=0,
            weight_bytes=0,
            supporting_file_count=0,
            supporting_bytes=0,
            total_selected_bytes=0,
            verified=False,
            reasons=[f"repo_unreachable:{type(exc).__name__}"],
        )

    siblings = getattr(info, "siblings", None) or []
    names = _sibling_names(siblings)
    resolved_revision = revision or str(getattr(info, "sha", "") or "")

    index_names = [n for n in names if n.endswith(_INDEX_SUFFIXES)]
    index_blobs = _fetch_index_blobs(entry, client, index_names, resolved_revision) if index_names else {}
    layout, layout_notes = select_checkpoint_layout(
        sibling_names=names,
        index_blobs=index_blobs,
        layout_hint=entry.checkpoint_layout_hint,
    )

    weight_bytes = 0
    supporting_bytes = 0
    if layout is not None and layout.all_paths:
        paths = list(layout.all_paths)
        for start in range(0, len(paths), 40):
            batch = paths[start : start + 40]
            for row in client.get_paths_info(
                entry.upstream_repo,
                batch,
                repo_type="model",
                revision=resolved_revision,
            ):
                size = int(getattr(row, "size", 0) or 0)
                rname = str(getattr(row, "path", "") or getattr(row, "rfilename", "") or "")
                if rname in layout.weight_paths or rname.split("/")[-1] in {
                    p.split("/")[-1] for p in layout.weight_paths
                }:
                    weight_bytes += size
                else:
                    supporting_bytes += size

    card = getattr(info, "card_data", None)
    license_id = ""
    if card is not None:
        license_id = str(getattr(card, "license", "") or "").strip().lower()
    gated = bool(getattr(info, "gated", False) or entry.gated)

    if entry.expected_license and license_id and license_id != entry.expected_license:
        reasons.append(f"license_mismatch:expected={entry.expected_license}:card={license_id}")
    if layout is None:
        reasons.append("no_complete_checkpoint_layout")
    elif not layout.weight_paths:
        reasons.append("layout_has_no_weight_shards")
    if layout and layout.duplicate_layouts_detected:
        reasons.append(f"alternate_layouts_present:{len(layout.duplicate_layouts_detected)}")
    if gated and not entry.gated:
        reasons.append("gated_repo_not_flagged_in_catalog")
    if entry.gated and not gated:
        reasons.append("catalog_gated_but_repo_public")

    total = weight_bytes + supporting_bytes
    if layout and total <= 0:
        reasons.append("selected_byte_total_unavailable")

    return UpstreamModelPreflight(
        model_id=entry.model_id,
        upstream_repo=entry.upstream_repo,
        source_revision=resolved_revision,
        license=license_id,
        gated=gated,
        native_precision=entry.native_precision,
        layout=layout,
        weight_shard_count=len(layout.weight_paths) if layout else 0,
        weight_bytes=weight_bytes,
        supporting_file_count=len(layout.supporting_paths) if layout else 0,
        supporting_bytes=supporting_bytes,
        total_selected_bytes=total,
        duplicate_layouts=list(layout.duplicate_layouts_detected) if layout else [],
        layout_selection_notes=layout_notes,
        verified=len(reasons) == 0,
        reasons=reasons,
    )


def preflight_catalog_upstream(
    catalog: SovereignNineCatalog,
    client: HfClient,
) -> List[UpstreamModelPreflight]:
    return [preflight_upstream_model(entry, client) for entry in catalog.models]


class HfApiClient:
    """Thin wrapper around huggingface_hub for production preflight."""

    def __init__(self) -> None:
        from huggingface_hub import HfApi, hf_hub_download

        self._api = HfApi()
        self._hf_hub_download = hf_hub_download

    def repo_info(self, repo_id: str, *, repo_type: str = "model", revision: Optional[str] = None) -> Any:
        return self._api.repo_info(repo_id, repo_type=repo_type, revision=revision)

    def get_paths_info(
        self,
        repo_id: str,
        paths: Sequence[str],
        *,
        repo_type: str = "model",
        revision: Optional[str] = None,
    ) -> Sequence[Any]:
        return self._api.get_paths_info(repo_id, list(paths), repo_type=repo_type, revision=revision)

    def hf_hub_download(
        self,
        repo_id: str,
        filename: str,
        *,
        repo_type: str = "model",
        revision: Optional[str] = None,
    ) -> str:
        return self._hf_hub_download(
            repo_id,
            filename,
            repo_type=repo_type,
            revision=revision,
        )