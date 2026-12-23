"""Mistral Small 4 preflight: metadata license, dual layout, mixed precision."""

from __future__ import annotations

import json
import tempfile
from dataclasses import dataclass, field
from typing import Any, List, Optional, Sequence

from src.acquisition.sovereign_nine.catalog import load_catalog
from src.acquisition.sovereign_nine.checkpoint_layout import select_checkpoint_layout
from src.acquisition.sovereign_nine.hf_preflight import preflight_upstream_model
from src.acquisition.sovereign_nine.license_provenance import resolve_license_provenance
from src.acquisition.sovereign_nine.precision_inference import infer_native_precision_from_config


MISTRAL_REVISION = "7ecb947bde3885a67436a956c76681660eb32456"  # pragma: allowlist secret
WEIGHT_BYTES = (
    49_078_433_296,
    49_132_710_896,
    22_711_829_744,
)


def _hf_shards() -> List[str]:
    return [
        "model-00001-of-00003.safetensors",
        "model-00002-of-00003.safetensors",
        "model-00003-of-00003.safetensors",
    ]


def _consolidated_shards() -> List[str]:
    return [f"consolidated-{i:05d}-of-00007.safetensors" for i in range(1, 8)]


def _mistral_siblings() -> List[str]:
    supporting = [
        "README.md",
        "SYSTEM_PROMPT.txt",
        "chat_template.jinja",
        "config.json",
        "generation_config.json",
        "model.safetensors.index.json",
        "consolidated.safetensors.index.json",
        "params.json",
        "processor_config.json",
        "tekken.json",
        "tokenizer.json",
        "tokenizer_config.json",
    ]
    return supporting + _hf_shards() + _consolidated_shards()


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
    tags: List[str] = field(default_factory=list)


@dataclass
class _Lfs:
    oid: str


@dataclass
class _PathInfo:
    size: int
    path: str
    lfs: Optional[_Lfs] = None


class MistralSmall4StubHf:
    def repo_info(self, repo_id: str, *, repo_type: str = "model", revision: Optional[str] = None) -> Any:
        return _RepoInfo(
            sha=MISTRAL_REVISION,
            siblings=[_Sibling(n) for n in _mistral_siblings()],
            card_data=_Card(),
        )

    def get_paths_info(
        self,
        repo_id: str,
        paths: Sequence[str],
        *,
        repo_type: str = "model",
        revision: Optional[str] = None,
    ) -> Sequence[_PathInfo]:
        shard_sizes = dict(zip(_hf_shards(), WEIGHT_BYTES))
        out: List[_PathInfo] = []
        for p in paths:
            base = p.split("/")[-1]
            if base in shard_sizes:
                out.append(
                    _PathInfo(
                        size=shard_sizes[base],
                        path=p,
                        lfs=_Lfs(oid=f"sha256:{'a' * 64}"),
                    )
                )
            else:
                out.append(_PathInfo(size=4096, path=p))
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
            json.dump(
                {
                    "metadata": {"total_size": 120_922_770_560},
                    "weight_map": {f"layer.{i}": shard for i, shard in enumerate(_hf_shards())},
                },
                fh,
            )
        elif filename == "config.json":
            json.dump(
                {
                    "dtype": "bfloat16",
                    "quantization_config": {"quant_method": "fp8", "activation_scheme": "static"},
                },
                fh,
            )
        else:
            json.dump({}, fh)
        fh.close()
        return fh.name


def test_metadata_license_without_license_file() -> None:
    info = MistralSmall4StubHf().repo_info("mistralai/Mistral-Small-4-119B-2603")
    provenance, blockers = resolve_license_provenance(
        repo_info=info,
        sibling_names=_mistral_siblings(),
        expected_license="apache-2.0",
        publisher="Mistral AI, France",
        repository="mistralai/Mistral-Small-4-119B-2603",
        source_revision=MISTRAL_REVISION,
    )
    assert blockers == []
    assert provenance.evidence_verified is True
    assert provenance.evidence_source == "huggingface_model_card"
    assert provenance.spdx_id == "apache-2.0"


def test_prefers_hf_three_shard_layout_over_consolidated() -> None:
    hf_index = {
        "metadata": {"total_size": 120_922_770_560},
        "weight_map": {f"l.{i}": s for i, s in enumerate(_hf_shards())},
    }
    consolidated_index = {
        "weight_map": {f"l.{i}": s for i, s in enumerate(_consolidated_shards())},
    }
    layout, notes = select_checkpoint_layout(
        sibling_names=_mistral_siblings(),
        index_blobs={
            "model.safetensors.index.json": hf_index,
            "consolidated.safetensors.index.json": consolidated_index,
        },
        layout_hint="native",
    )
    assert layout is not None
    assert layout.layout_id == "model.safetensors.index.json"
    assert len(layout.weight_paths) == 3
    assert "consolidated.safetensors.index.json" in layout.duplicate_layouts_detected
    for required in (
        "SYSTEM_PROMPT.txt",
        "params.json",
        "tekken.json",
        "chat_template.jinja",
        "processor_config.json",
    ):
        assert required in {p.split("/")[-1] for p in layout.supporting_paths}


def test_mistral_small_4_preflight_verifies() -> None:
    entry = load_catalog().model_by_id("mistral_small_4")
    assert entry is not None
    assert entry.pinned_source_revision == MISTRAL_REVISION
    result = preflight_upstream_model(entry, MistralSmall4StubHf())
    assert result.verified is True, result.reasons
    assert result.weight_shard_count == 3
    assert result.native_precision == "fp8_bf16_mixed"
    assert result.license_provenance is not None
    assert result.license_provenance.evidence_verified is True
    assert result.total_selected_bytes == sum(WEIGHT_BYTES) + result.supporting_bytes
    assert "consolidated-" not in "".join(result.layout.weight_paths if result.layout else [])


def test_infer_fp8_bf16_mixed_from_config() -> None:
    label = infer_native_precision_from_config(
        {"dtype": "bfloat16", "quantization_config": {"quant_method": "fp8"}}
    )
    assert label == "fp8_bf16_mixed"