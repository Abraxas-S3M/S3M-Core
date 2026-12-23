"""HF preflight layout validation (GPT-OSS structure and edge cases)."""

from __future__ import annotations

import json
import tempfile
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence

from src.acquisition.sovereign_nine.catalog import SovereignNineModelEntry
from src.acquisition.sovereign_nine.hf_preflight import preflight_upstream_model
from src.acquisition.sovereign_nine.checkpoint_layout import select_checkpoint_layout


def _gpt_oss_mxfp4_shards() -> List[str]:
    return [f"model-{i:05d}-of-00014.safetensors" for i in range(15)]


def _gpt_oss_original_shards() -> List[str]:
    return [f"original/model--{i:05d}-of-00007.safetensors" for i in range(1, 8)]


def _gpt_oss_siblings() -> List[str]:
    supporting = [
        "LICENSE",
        "README.md",
        "chat_template.jinja",
        "config.json",
        "generation_config.json",
        "model.safetensors.index.json",
        "original/model.safetensors.index.json",
        "original/config.json",
        "special_tokens_map.json",
        "tokenizer.json",
        "tokenizer_config.json",
    ]
    return supporting + _gpt_oss_mxfp4_shards() + _gpt_oss_original_shards()


def _write_index(path: str, weight_map: Dict[str, str], *, total_size: int) -> None:
    doc = {"metadata": {"total_size": total_size, "format": "MXFP4"}, "weight_map": weight_map}
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(doc, fh)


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


@dataclass
class _PathInfo:
    size: int
    path: str


class GptOssStubHf:
    """Mirrors openai/gpt-oss-120b @ b5c939de without downloading weights."""

    REVISION = "b5c939de8f754692c1647ca79fbf85e8c1e70f8a"  # pragma: allowlist secret
    WEIGHT_BYTES_EACH = 4_349_925_888  # ~65.25 GiB / 15 shards (approximate)

    def __init__(self) -> None:
        self._mx_index: Optional[str] = None
        self._orig_index: Optional[str] = None

    def repo_info(self, repo_id: str, *, repo_type: str = "model", revision: Optional[str] = None) -> Any:
        siblings = [_Sibling(n) for n in _gpt_oss_siblings()]
        return _RepoInfo(sha=self.REVISION, siblings=siblings, card_data=_Card())

    def get_paths_info(
        self,
        repo_id: str,
        paths: Sequence[str],
        *,
        repo_type: str = "model",
        revision: Optional[str] = None,
    ) -> Sequence[_PathInfo]:
        out: List[_PathInfo] = []
        mx = set(_gpt_oss_mxfp4_shards())
        for p in paths:
            if p in mx or p.split("/")[-1] in {s.split("/")[-1] for s in mx}:
                out.append(_PathInfo(size=self.WEIGHT_BYTES_EACH, path=p))
            elif p.endswith(".json") or p.endswith(".jinja") or p in ("LICENSE", "README.md"):
                out.append(_PathInfo(size=4096, path=p))
            else:
                out.append(_PathInfo(size=0, path=p))
        return out

    def hf_hub_download(
        self,
        repo_id: str,
        filename: str,
        *,
        repo_type: str = "model",
        revision: Optional[str] = None,
    ) -> str:
        fh = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
        if filename == "model.safetensors.index.json":
            wmap = {f"layer.{i}": shard for i, shard in enumerate(_gpt_oss_mxfp4_shards())}
            _write_index(fh.name, wmap, total_size=65_248_815_744)
        elif filename == "original/model.safetensors.index.json":
            shards = _gpt_oss_original_shards()
            wmap = {f"layer.{i}": shard for i, shard in enumerate(shards)}
            _write_index(fh.name, wmap, total_size=65_248_815_744)
        else:
            json.dump({"weight_map": {}}, fh)
        fh.close()
        return fh.name


def _gpt_entry() -> SovereignNineModelEntry:
    from src.acquisition.sovereign_nine.catalog import load_catalog

    entry = load_catalog().model_by_id("gpt_oss_120b")
    assert entry is not None
    return entry


def test_gpt_oss_structure_verifies_with_alternate_layout_warning() -> None:
    result = preflight_upstream_model(_gpt_entry(), GptOssStubHf())
    assert result.verified is True
    assert result.warnings == ["alternate_layouts_present:1"]
    assert result.reasons == []
    assert result.layout is not None
    assert result.layout.layout_id == "model.safetensors.index.json"
    assert result.duplicate_layouts == ["original/model.safetensors.index.json"]
    assert result.weight_shard_count == 15
    assert "original/" not in "".join(result.layout.weight_paths)
    assert "original/config.json" not in result.layout.supporting_paths
    assert result.layout.layout_id in result.layout.supporting_paths
    assert result.weight_bytes == 15 * GptOssStubHf.WEIGHT_BYTES_EACH


def test_incomplete_selected_layout_blocks() -> None:
    siblings = ["config.json", "tokenizer.json", "LICENSE", "model.safetensors.index.json"]
    index = {
        "weight_map": {
            "a": "model-00001-of-00002.safetensors",
            "b": "model-00002-of-00002.safetensors",
        }
    }
    layout, notes = select_checkpoint_layout(
        sibling_names=siblings,
        index_blobs={"model.safetensors.index.json": index},
        layout_hint="native",
    )
    assert layout is not None
    from src.acquisition.sovereign_nine.hf_preflight import _validate_selected_layout

    reasons, warnings = _validate_selected_layout(
        layout=layout,
        sibling_names=siblings,
        path_sizes={"config.json": 1, "tokenizer.json": 1, "LICENSE": 1, "model.safetensors.index.json": 1},
        path_digests={},
        layout_notes=notes,
    )
    assert "missing_weight_shards:2" in reasons


def test_ambiguous_layout_selection_blocks() -> None:
    siblings = [
        "config.json",
        "tokenizer.json",
        "LICENSE",
        "tree_a/model.safetensors.index.json",
        "tree_b/model.safetensors.index.json",
        "model-00001-of-00002.safetensors",
        "model-00002-of-00002.safetensors",
        "alt/model-00001-of-00002.safetensors",
        "alt/model-00002-of-00002.safetensors",
    ]
    index_a = {
        "weight_map": {
            "a": "model-00001-of-00002.safetensors",
            "b": "model-00002-of-00002.safetensors",
        }
    }
    index_b = {
        "weight_map": {
            "a": "alt/model-00001-of-00002.safetensors",
            "b": "alt/model-00002-of-00002.safetensors",
        }
    }
    _layout, notes = select_checkpoint_layout(
        sibling_names=siblings,
        index_blobs={
            "tree_a/model.safetensors.index.json": index_a,
            "tree_b/model.safetensors.index.json": index_b,
        },
        layout_hint="native",
    )
    assert "ambiguous_layout_selection" in notes


def test_selected_inventory_excludes_alternate_weight_files() -> None:
    siblings = _gpt_oss_siblings()
    mx_index = {f"layer.{i}": shard for i, shard in enumerate(_gpt_oss_mxfp4_shards())}
    alt_index = {f"layer.{i}": shard for i, shard in enumerate(_gpt_oss_original_shards())}
    layout, _ = select_checkpoint_layout(
        sibling_names=siblings,
        index_blobs={
            "model.safetensors.index.json": {"weight_map": mx_index},
            "original/model.safetensors.index.json": {"weight_map": alt_index},
        },
        layout_hint="mxfp4",
    )
    assert layout is not None
    combined = set(layout.all_paths)
    assert not any(p.startswith("original/") and p.endswith(".safetensors") for p in combined)
    assert len(layout.weight_paths) == 15