"""Mistral Large 3 metadata preflight (675B consolidated tree)."""

from __future__ import annotations

import json
import tempfile
from dataclasses import dataclass
from typing import Any, List, Optional, Sequence

from src.acquisition.sovereign_nine.catalog import load_catalog
from src.acquisition.sovereign_nine.hf_preflight import preflight_upstream_model

REVISION = "d40f4a01762df1a55ad689849582b3a3d2b21a7b"  # pragma: allowlist secret
SHARD_COUNT = 272


def _shard_names() -> List[str]:
    return [f"consolidated-{i:05d}-of-{SHARD_COUNT:05d}.safetensors" for i in range(1, SHARD_COUNT + 1)]


@dataclass
class _Sibling:
    rfilename: str


@dataclass
class _Card:
    license: str = "apache-2.0"


@dataclass
class _RepoInfo:
    sha: str
    siblings: List[_Sibling]
    card_data: _Card
    gated: bool = False


class MistralLarge3StubHf:
    def repo_info(self, repo_id: str, *, repo_type: str = "model", revision: Optional[str] = None) -> Any:
        sibs = [_Sibling(n) for n in ["README.md", "params.json", "tekken.json", "consolidated.safetensors.index.json"]]
        sibs.extend(_Sibling(n) for n in _shard_names())
        return _RepoInfo(sha=REVISION, siblings=sibs, card_data=_Card())

    def get_paths_info(
        self,
        repo_id: str,
        paths: Sequence[str],
        *,
        repo_type: str = "model",
        revision: Optional[str] = None,
    ) -> Sequence[Any]:
        return []

    def hf_hub_download(
        self,
        repo_id: str,
        filename: str,
        *,
        repo_type: str = "model",
        revision: Optional[str] = None,
    ) -> str:
        weight_map = {f"layer.{i}": _shard_names()[i % SHARD_COUNT] for i in range(SHARD_COUNT)}
        payload = {"metadata": {"format": "bf16"}, "weight_map": weight_map}
        fh = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
        json.dump(payload, fh)
        fh.close()
        return fh.name


def test_mistral_large_3_metadata_preflight_verifies() -> None:
    entry = load_catalog().model_by_id("mistral_large_3")
    assert entry is not None
    assert entry.metadata_preflight_only
    result = preflight_upstream_model(entry, MistralLarge3StubHf())
    assert result.verified is True
    assert result.skip_upstream_weight_enumeration is True
    assert result.weight_shard_count == SHARD_COUNT
    assert result.source_revision == REVISION