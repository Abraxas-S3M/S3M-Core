"""Snowflake Arctic metadata preflight (480B instruct)."""

from __future__ import annotations

import json
import tempfile
from dataclasses import dataclass
from typing import Any, List, Optional, Sequence

from src.acquisition.sovereign_nine.catalog import load_catalog
from src.acquisition.sovereign_nine.hf_preflight import preflight_upstream_model

REVISION = "be318cae5aba5291208f27d30991a5150500887d"  # pragma: allowlist secret
SHARD_COUNT = 194


def _shard_names() -> List[str]:
    return [f"model-{i:05d}-of-{SHARD_COUNT:05d}.safetensors" for i in range(1, SHARD_COUNT + 1)]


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


class SnowflakeArcticStubHf:
    def repo_info(self, repo_id: str, *, repo_type: str = "model", revision: Optional[str] = None) -> Any:
        supporting = [
            "README.md",
            "config.json",
            "generation_config.json",
            "model.safetensors.index.json",
            "tokenizer.json",
            "tokenizer_config.json",
        ]
        sibs = [_Sibling(n) for n in supporting + _shard_names()]
        return _RepoInfo(sha=REVISION, siblings=sibs, card_data=_Card())

    def get_paths_info(self, *args: Any, **kwargs: Any) -> Sequence[Any]:
        return []

    def hf_hub_download(self, repo_id: str, filename: str, **kwargs: Any) -> str:
        weight_map = {f"layer.{i}": _shard_names()[i % SHARD_COUNT] for i in range(SHARD_COUNT)}
        payload = {"metadata": {"format": "bf16"}, "weight_map": weight_map}
        fh = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
        json.dump(payload, fh)
        fh.close()
        return fh.name


def test_snowflake_arctic_metadata_preflight_verifies() -> None:
    entry = load_catalog().model_by_id("snowflake_arctic")
    assert entry is not None
    result = preflight_upstream_model(entry, SnowflakeArcticStubHf())
    assert result.verified is True
    assert result.weight_shard_count == SHARD_COUNT