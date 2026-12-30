"""Grok-1 metadata preflight via native ckpt-0 adapter."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, List, Optional, Sequence

from src.acquisition.sovereign_nine.catalog import load_catalog
from src.acquisition.sovereign_nine.hf_preflight import preflight_upstream_model

REVISION = "5de83eb225f49624b424f1c8aa74f96983b5885c"  # pragma: allowlist secret
TENSOR_COUNT = 770


def _tensor_names() -> List[str]:
    return [f"ckpt-0/tensor{i:05d}_000" for i in range(TENSOR_COUNT)]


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


class Grok1StubHf:
    def repo_info(self, repo_id: str, *, repo_type: str = "model", revision: Optional[str] = None) -> Any:
        sibs = [_Sibling("README.md"), _Sibling("RELEASE")]
        sibs.extend(_Sibling(n) for n in _tensor_names())
        return _RepoInfo(sha=REVISION, siblings=sibs, card_data=_Card())

    def get_paths_info(self, *args: Any, **kwargs: Any) -> Sequence[Any]:
        return []

    def hf_hub_download(self, *args: Any, **kwargs: Any) -> str:
        raise AssertionError("metadata preflight must not download grok weight tensors")


def test_grok_1_metadata_preflight_verifies_native_layout() -> None:
    entry = load_catalog().model_by_id("grok_1")
    assert entry is not None
    assert entry.checkpoint_adapter == "grok_native"
    result = preflight_upstream_model(entry, Grok1StubHf())
    assert result.verified is True
    assert result.layout is not None
    assert result.layout.layout_id == "xai_grok_ckpt_0"
    assert result.weight_shard_count == TENSOR_COUNT