"""Read-only Hugging Face upstream verification for Sovereign Nine models."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Protocol, Sequence

from src.acquisition.sovereign_nine.catalog import SovereignNineCatalog, SovereignNineModelEntry
from src.acquisition.sovereign_nine.checkpoint_layout import (
    CheckpointLayout,
    load_index_blob,
    select_checkpoint_layout,
)
from src.acquisition.sovereign_nine.license_provenance import LicenseProvenance, resolve_license_provenance
from src.acquisition.sovereign_nine.precision_inference import load_config_precision_from_path
from src.acquisition.sovereign_nine.grok_checkpoint import select_grok_checkpoint_layout
from src.acquisition.sovereign_nine.transfer.upstream_digest import _digest_from_row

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
    warnings: List[str] = field(default_factory=list)
    reasons: List[str] = field(default_factory=list)
    skip_upstream_weight_enumeration: bool = False
    license_provenance: Optional[LicenseProvenance] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "model_id": self.model_id,
            "upstream_repo": self.upstream_repo,
            "source_revision": self.source_revision,
            "license": self.license,
            "license_provenance": self.license_provenance.to_dict() if self.license_provenance else None,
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
            "warnings": list(self.warnings),
            "verified": self.verified,
            "reasons": list(self.reasons),
            "skip_upstream_weight_enumeration": self.skip_upstream_weight_enumeration,
        }


def _sibling_names(siblings: Sequence[Any]) -> List[str]:
    return [str(getattr(row, "rfilename", "") or "") for row in siblings]


def _path_info_lookup(
    entry: SovereignNineModelEntry,
    client: HfClient,
    paths: Sequence[str],
    revision: str,
) -> tuple[Dict[str, int], Dict[str, str]]:
    """Map repo-relative path to byte size and trusted sha256 (LFS OID) when published."""
    sizes: Dict[str, int] = {}
    digests: Dict[str, str] = {}
    if not paths:
        return sizes, digests
    path_list = list(paths)
    for start in range(0, len(path_list), 40):
        batch = path_list[start : start + 40]
        for row in client.get_paths_info(
            entry.upstream_repo,
            batch,
            repo_type="model",
            revision=revision,
        ):
            rname = str(getattr(row, "path", "") or getattr(row, "rfilename", "") or "")
            size, trusted = _digest_from_row(row)
            sizes[rname] = size
            if trusted:
                digests[rname] = trusted
    return sizes, digests


def _resolve_path_size(path: str, path_sizes: Mapping[str, int]) -> int:
    size = int(path_sizes.get(path, 0) or 0)
    if size > 0:
        return size
    base = path.split("/")[-1]
    for key, val in path_sizes.items():
        if key.split("/")[-1] == base:
            return int(val or 0)
    return 0


def _resolve_path_digest(path: str, path_digests: Mapping[str, str]) -> str:
    digest = str(path_digests.get(path, "") or "")
    if digest:
        return digest
    base = path.split("/")[-1]
    for key, val in path_digests.items():
        if key.split("/")[-1] == base:
            return str(val or "")
    return ""


def _validate_selected_layout(
    *,
    layout: CheckpointLayout,
    sibling_names: Sequence[str],
    path_sizes: Mapping[str, int],
    path_digests: Mapping[str, str],
    layout_notes: Sequence[str],
    required_supporting_files: Sequence[str] = (),
    expected_weight_shard_count: int = 0,
) -> tuple[List[str], List[str]]:
    """Return blocking reasons and non-blocking warnings for the chosen checkpoint."""
    blocking: List[str] = []
    warnings: List[str] = []
    names = set(sibling_names)

    if "ambiguous_layout_selection" in layout_notes:
        blocking.append("ambiguous_layout_selection")
    if layout.duplicate_layouts_detected:
        warnings.append(f"alternate_layouts_present:{len(layout.duplicate_layouts_detected)}")

    weights = list(layout.weight_paths)
    if len(weights) != len(set(weights)):
        blocking.append(f"duplicate_weight_shards:{len(weights) - len(set(weights))}")

    missing = [p for p in weights if p not in names]
    if missing:
        blocking.append(f"missing_weight_shards:{len(missing)}")

    zero_or_unknown = [p for p in weights if _resolve_path_size(p, path_sizes) <= 0]
    if zero_or_unknown:
        blocking.append(f"weight_shard_size_unavailable:{len(zero_or_unknown)}")

    # Mixed-layout guard: subdirectory indices must not reference root-level weight files.
    chosen_dir = ""
    if "/" in layout.layout_id:
        chosen_dir = f"{layout.layout_id.rsplit('/', 1)[0]}/"
    mixed = [p for p in weights if chosen_dir and not p.startswith(chosen_dir)]
    if mixed:
        blocking.append(f"mixed_layout_weight_paths:{len(mixed)}")

    supporting_bases = {p.split("/")[-1] for p in layout.supporting_paths}
    if layout.layout_id not in layout.supporting_paths:
        blocking.append("selected_index_missing_from_inventory")
    if "config.json" not in supporting_bases:
        blocking.append("missing_config_json")
    if not ({"tokenizer.json", "tokenizer.model"} & supporting_bases):
        blocking.append("missing_tokenizer")

    if expected_weight_shard_count > 0 and len(weights) != expected_weight_shard_count:
        blocking.append(
            f"weight_shard_count_mismatch:expected={expected_weight_shard_count}:got={len(weights)}"
        )

    required = [str(x).strip() for x in required_supporting_files if str(x).strip()]
    if required:
        present_bases = {n.split("/")[-1] for n in names}
        missing_support = [name for name in required if name not in present_bases]
        if missing_support:
            blocking.append(f"missing_required_supporting_files:{len(missing_support)}")
        not_inventoried = [
            name for name in required if name in present_bases and name not in supporting_bases
        ]
        if not_inventoried:
            blocking.append(f"required_supporting_not_in_inventory:{len(not_inventoried)}")

    if expected_weight_shard_count > 0:
        missing_digest = [
            p
            for p in weights
            if _resolve_path_size(p, path_sizes) > 0 and not _resolve_path_digest(p, path_digests)
        ]
        if missing_digest:
            blocking.append(f"missing_trusted_weight_digest:{len(missing_digest)}")

    return blocking, warnings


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


def _metadata_preflight_upstream(
    entry: SovereignNineModelEntry,
    client: HfClient,
) -> UpstreamModelPreflight:
    """Repo, license, revision, and inventory only — no weight byte transfer or digest sweep."""
    reasons: List[str] = []
    warnings: List[str] = ["metadata_preflight_only:no_large_transfer"]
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
            skip_upstream_weight_enumeration=True,
        )

    siblings = getattr(info, "siblings", None) or []
    names = _sibling_names(siblings)
    resolved_revision = revision or str(getattr(info, "sha", "") or "")

    layout: Optional[CheckpointLayout]
    layout_notes: List[str]
    if entry.checkpoint_adapter == "grok_native" or entry.checkpoint_layout_hint == "xai_grok_native":
        layout, layout_notes = select_grok_checkpoint_layout(names)
    else:
        index_names = [n for n in names if n.endswith(_INDEX_SUFFIXES)]
        index_blobs = _fetch_index_blobs(entry, client, index_names, resolved_revision) if index_names else {}
        layout, layout_notes = select_checkpoint_layout(
            sibling_names=names,
            index_blobs=index_blobs,
            layout_hint=entry.checkpoint_layout_hint,
        )

    gated = bool(getattr(info, "gated", False) or entry.gated)
    license_provenance, license_blockers = resolve_license_provenance(
        repo_info=info,
        sibling_names=names,
        expected_license=entry.expected_license,
        publisher=entry.publisher,
        repository=entry.upstream_repo,
        source_revision=resolved_revision,
    )
    reasons.extend(license_blockers)

    pinned = (entry.pinned_source_revision or "").strip()
    if pinned and resolved_revision and pinned != resolved_revision:
        reasons.append(f"revision_mismatch:pinned={pinned}:resolved={resolved_revision}")

    if layout is None:
        reasons.append("no_complete_checkpoint_layout")
    elif not layout.weight_paths:
        reasons.append("layout_has_no_weight_shards")
    else:
        if entry.expected_weight_shard_count > 0 and len(layout.weight_paths) != entry.expected_weight_shard_count:
            reasons.append(
                f"weight_shard_count_mismatch:expected={entry.expected_weight_shard_count}:"
                f"got={len(layout.weight_paths)}"
            )
        present_bases = {n.split("/")[-1] for n in names}
        missing_support = [f for f in entry.required_supporting_files if f not in present_bases]
        if missing_support:
            reasons.append(f"missing_required_supporting_files:{len(missing_support)}")

    if gated and not entry.gated:
        reasons.append("gated_repo_not_flagged_in_catalog")
    if entry.gated and not gated:
        reasons.append("catalog_gated_but_repo_public")

    return UpstreamModelPreflight(
        model_id=entry.model_id,
        upstream_repo=entry.upstream_repo,
        source_revision=resolved_revision,
        license=license_provenance.spdx_id,
        gated=gated,
        native_precision=entry.native_precision,
        layout=layout,
        weight_shard_count=len(layout.weight_paths) if layout else 0,
        weight_bytes=0,
        supporting_file_count=len(layout.supporting_paths) if layout else 0,
        supporting_bytes=0,
        total_selected_bytes=0,
        duplicate_layouts=list(layout.duplicate_layouts_detected) if layout else [],
        layout_selection_notes=layout_notes,
        warnings=warnings,
        verified=len(reasons) == 0,
        reasons=reasons,
        license_provenance=license_provenance,
        skip_upstream_weight_enumeration=True,
    )


def preflight_upstream_model(
    entry: SovereignNineModelEntry,
    client: HfClient,
) -> UpstreamModelPreflight:
    if entry.metadata_preflight_only:
        return _metadata_preflight_upstream(entry, client)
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
    warnings: List[str] = []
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

    path_sizes: Dict[str, int] = {}
    path_digests: Dict[str, str] = {}
    weight_bytes = 0
    supporting_bytes = 0
    if layout is not None and layout.all_paths:
        path_sizes, path_digests = _path_info_lookup(entry, client, layout.all_paths, resolved_revision)
        weight_set = set(layout.weight_paths)
        weight_bases = {p.split("/")[-1] for p in layout.weight_paths}
        for path in layout.all_paths:
            size = _resolve_path_size(path, path_sizes)
            if path in weight_set or path.split("/")[-1] in weight_bases:
                weight_bytes += size
            else:
                supporting_bytes += size

    gated = bool(getattr(info, "gated", False) or entry.gated)

    license_provenance, license_blockers = resolve_license_provenance(
        repo_info=info,
        sibling_names=names,
        expected_license=entry.expected_license,
        publisher=entry.publisher,
        repository=entry.upstream_repo,
        source_revision=resolved_revision,
    )
    license_id = license_provenance.spdx_id
    reasons.extend(license_blockers)

    resolved_precision = entry.native_precision
    if layout is not None and "config.json" in names:
        try:
            config_path = client.hf_hub_download(
                entry.upstream_repo,
                "config.json",
                repo_type="model",
                revision=resolved_revision,
            )
            inferred = load_config_precision_from_path(config_path)
            if inferred:
                resolved_precision = inferred
        except Exception:
            warnings.append("config_precision_probe_failed")

    if layout is None:
        reasons.append("no_complete_checkpoint_layout")
    elif not layout.weight_paths:
        reasons.append("layout_has_no_weight_shards")
    pinned = (entry.pinned_source_revision or "").strip()
    if pinned and resolved_revision and pinned != resolved_revision:
        reasons.append(f"revision_mismatch:pinned={pinned}:resolved={resolved_revision}")

    if layout is not None:
        layout_blockers, layout_warnings = _validate_selected_layout(
            layout=layout,
            sibling_names=names,
            path_sizes=path_sizes,
            path_digests=path_digests,
            layout_notes=layout_notes,
            required_supporting_files=entry.required_supporting_files,
            expected_weight_shard_count=entry.expected_weight_shard_count,
        )
        reasons.extend(layout_blockers)
        warnings.extend(layout_warnings)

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
        native_precision=resolved_precision,
        layout=layout,
        weight_shard_count=len(layout.weight_paths) if layout else 0,
        weight_bytes=weight_bytes,
        supporting_file_count=len(layout.supporting_paths) if layout else 0,
        supporting_bytes=supporting_bytes,
        total_selected_bytes=total,
        duplicate_layouts=list(layout.duplicate_layouts_detected) if layout else [],
        layout_selection_notes=layout_notes,
        warnings=warnings,
        verified=len(reasons) == 0,
        reasons=reasons,
        license_provenance=license_provenance,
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