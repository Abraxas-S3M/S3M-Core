"""Read-only Hugging Face upstream verification for Sovereign Nine models."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Protocol, Sequence

from src.acquisition.sovereign_nine.catalog import SovereignNineCatalog, SovereignNineModelEntry

_WEIGHT_SUFFIXES = (".safetensors", ".bin")


class HfClient(Protocol):
    def repo_info(self, repo_id: str, *, repo_type: str = "model") -> Any:
        ...

    def get_paths_info(self, repo_id: str, paths: Sequence[str], *, repo_type: str = "model") -> Sequence[Any]:
        ...


@dataclass
class UpstreamModelPreflight:
    model_id: str
    upstream_repo: str
    source_revision: str
    license: str
    gated: bool
    weight_shard_count: int
    weight_bytes: int
    total_repo_files: int
    verified: bool
    reasons: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "model_id": self.model_id,
            "upstream_repo": self.upstream_repo,
            "source_revision": self.source_revision,
            "license": self.license,
            "gated": self.gated,
            "weight_shard_count": self.weight_shard_count,
            "weight_bytes": self.weight_bytes,
            "total_repo_files": self.total_repo_files,
            "verified": self.verified,
            "reasons": list(self.reasons),
        }


def _weight_paths(siblings: Sequence[Any]) -> List[str]:
    out: List[str] = []
    for row in siblings:
        name = str(getattr(row, "rfilename", "") or "")
        if name.endswith(_WEIGHT_SUFFIXES):
            out.append(name)
    return out


def preflight_upstream_model(
    entry: SovereignNineModelEntry,
    client: HfClient,
) -> UpstreamModelPreflight:
    reasons: List[str] = []
    try:
        info = client.repo_info(entry.upstream_repo, repo_type="model")
    except Exception as exc:
        return UpstreamModelPreflight(
            model_id=entry.model_id,
            upstream_repo=entry.upstream_repo,
            source_revision="",
            license="",
            gated=entry.gated,
            weight_shard_count=0,
            weight_bytes=0,
            total_repo_files=0,
            verified=False,
            reasons=[f"repo_unreachable:{type(exc).__name__}"],
        )

    siblings = getattr(info, "siblings", None) or []
    weight_paths = _weight_paths(siblings)
    weight_bytes = 0
    if weight_paths:
        for start in range(0, len(weight_paths), 40):
            batch = weight_paths[start : start + 40]
            for row in client.get_paths_info(entry.upstream_repo, batch, repo_type="model"):
                weight_bytes += int(getattr(row, "size", 0) or 0)

    card = getattr(info, "card_data", None)
    license_id = ""
    if card is not None:
        license_id = str(getattr(card, "license", "") or "").strip().lower()
    gated = bool(getattr(info, "gated", False) or entry.gated)

    if entry.expected_license and license_id and license_id != entry.expected_license:
        reasons.append(f"license_mismatch:expected={entry.expected_license}:card={license_id}")
    if not weight_paths:
        reasons.append("no_weight_shards_found")
    if weight_bytes <= 0:
        reasons.append("weight_byte_total_unavailable")

    revision = str(getattr(info, "sha", "") or "")
    return UpstreamModelPreflight(
        model_id=entry.model_id,
        upstream_repo=entry.upstream_repo,
        source_revision=revision,
        license=license_id,
        gated=gated,
        weight_shard_count=len(weight_paths),
        weight_bytes=weight_bytes,
        total_repo_files=len(siblings),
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
        from huggingface_hub import HfApi

        self._api = HfApi()

    def repo_info(self, repo_id: str, *, repo_type: str = "model") -> Any:
        return self._api.repo_info(repo_id, repo_type=repo_type)

    def get_paths_info(self, repo_id: str, paths: Sequence[str], *, repo_type: str = "model") -> Sequence[Any]:
        return self._api.get_paths_info(repo_id, list(paths), repo_type=repo_type)