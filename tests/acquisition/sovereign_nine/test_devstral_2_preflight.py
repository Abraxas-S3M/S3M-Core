"""Devstral 2 preflight: publisher prompts, 27-shard layout, mixed precision, license other."""

from __future__ import annotations

import json
import tempfile
from dataclasses import dataclass, field
from typing import Any, List, Optional, Sequence

from src.acquisition.sovereign_nine.allied_catalog import load_allied_catalog
from src.acquisition.sovereign_nine.checkpoint_layout import select_checkpoint_layout
from src.acquisition.sovereign_nine.hf_preflight import preflight_upstream_model
from src.acquisition.sovereign_nine.license_provenance import resolve_license_provenance
from src.acquisition.sovereign_nine.precision_inference import infer_native_precision_from_config

DEVSTRAL_REVISION = "9e1ea36ef022e0eeee598f0edbd27a54b8e09334"  # pragma: allowlist secret
WEIGHT_BYTES = (
    4932554972,
    4857159948,
    4832044552,
    4857159964,
    4832044640,
    4857160028,
    4832044640,
    4857160028,
    4832044640,
    4857160028,
    4832044640,
    4857160028,
    4832044640,
    4857160028,
    4832044640,
    4857160028,
    4832044640,
    4857160028,
    4832044640,
    4857160028,
    4832044640,
    4857160028,
    4832044640,
    4857160028,
    4832044640,
    3825383836,
    3221225600,
)


def _hf_shards() -> List[str]:
    return [f"model-{i:05d}-of-00027.safetensors" for i in range(1, 28)]


def _consolidated_shards() -> List[str]:
    return [f"consolidated-{i:05d}-of-00027.safetensors" for i in range(1, 28)]


def _devstral_siblings() -> List[str]:
    supporting = [
        "LICENSE",
        "README.md",
        "CHAT_SYSTEM_PROMPT.txt",
        "VIBE_SYSTEM_PROMPT.txt",
        "chat_template.jinja",
        "config.json",
        "generation_config.json",
        "model.safetensors.index.json",
        "consolidated.safetensors.index.json",
        "params.json",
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
    license: str = "other"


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


class Devstral2StubHf:
    def repo_info(self, repo_id: str, *, repo_type: str = "model", revision: Optional[str] = None) -> Any:
        return _RepoInfo(
            sha=DEVSTRAL_REVISION,
            siblings=[_Sibling(n) for n in _devstral_siblings()],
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
                        lfs=_Lfs(oid=f"sha256:{'b' * 64}"),
                    )
                )
            else:
                out.append(_PathInfo(size=8192, path=p))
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
                    "metadata": {"total_size": sum(WEIGHT_BYTES)},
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


def test_license_other_with_publisher_license_file() -> None:
    info = Devstral2StubHf().repo_info("mistralai/Devstral-2-123B-Instruct-2512")
    provenance, blockers = resolve_license_provenance(
        repo_info=info,
        sibling_names=_devstral_siblings(),
        expected_license="other",
        publisher="Mistral AI, France",
        repository="mistralai/Devstral-2-123B-Instruct-2512",
        source_revision=DEVSTRAL_REVISION,
    )
    assert blockers == []
    assert provenance.evidence_verified is True
    assert provenance.spdx_id == "other"
    assert provenance.evidence_source == "huggingface_model_card"


def test_blocking_when_publisher_prompt_files_missing() -> None:
    entry = load_allied_catalog().model_by_id("devstral_2")
    assert entry is not None
    trimmed = [n for n in _devstral_siblings() if n not in {"CHAT_SYSTEM_PROMPT.txt", "VIBE_SYSTEM_PROMPT.txt"}]

    class _Trimmed(Devstral2StubHf):
        def repo_info(self, repo_id: str, *, repo_type: str = "model", revision: Optional[str] = None) -> Any:
            return _RepoInfo(
                sha=DEVSTRAL_REVISION,
                siblings=[_Sibling(n) for n in trimmed],
                card_data=_Card(),
            )

    result = preflight_upstream_model(entry, _Trimmed())
    assert result.verified is False
    assert any("missing_required_supporting_files" in r for r in result.reasons)


def test_prefers_hf_twenty_seven_shard_layout_over_consolidated() -> None:
    hf_index = {
        "metadata": {"total_size": sum(WEIGHT_BYTES)},
        "weight_map": {f"l.{i}": s for i, s in enumerate(_hf_shards())},
    }
    consolidated_index = {
        "weight_map": {f"l.{i}": s for i, s in enumerate(_consolidated_shards())},
    }
    layout, notes = select_checkpoint_layout(
        sibling_names=_devstral_siblings(),
        index_blobs={
            "model.safetensors.index.json": hf_index,
            "consolidated.safetensors.index.json": consolidated_index,
        },
        layout_hint="native",
    )
    assert layout is not None
    assert layout.layout_id == "model.safetensors.index.json"
    assert len(layout.weight_paths) == 27
    assert "consolidated.safetensors.index.json" in layout.duplicate_layouts_detected
    bases = {p.split("/")[-1] for p in layout.supporting_paths}
    for required in (
        "CHAT_SYSTEM_PROMPT.txt",
        "VIBE_SYSTEM_PROMPT.txt",
        "LICENSE",
        "params.json",
        "tekken.json",
        "chat_template.jinja",
    ):
        assert required in bases


def test_devstral_2_preflight_verifies() -> None:
    entry = load_allied_catalog().model_by_id("devstral_2")
    assert entry is not None
    assert entry.pinned_source_revision == DEVSTRAL_REVISION
    assert entry.expected_weight_shard_count == 27
    result = preflight_upstream_model(entry, Devstral2StubHf())
    assert result.verified is True, result.reasons
    assert result.weight_shard_count == 27
    assert result.native_precision == "fp8_bf16_mixed"
    assert result.license_provenance is not None
    assert result.license_provenance.spdx_id == "other"
    assert result.supporting_file_count == 12
    assert result.total_selected_bytes == sum(WEIGHT_BYTES) + result.supporting_bytes
    assert "consolidated-" not in "".join(result.layout.weight_paths if result.layout else [])


def test_infer_fp8_bf16_mixed_for_devstral_config() -> None:
    label = infer_native_precision_from_config(
        {"dtype": "bfloat16", "quantization_config": {"quant_method": "fp8"}}
    )
    assert label == "fp8_bf16_mixed"