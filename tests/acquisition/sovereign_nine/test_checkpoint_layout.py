"""Checkpoint layout selection tests."""

from __future__ import annotations

from src.acquisition.sovereign_nine.checkpoint_layout import select_checkpoint_layout


def test_selects_bf16_index_over_fp8_shards() -> None:
    siblings = [
        "config.json",
        "model.safetensors.index.json",
        "model.safetensors.index.fp8.json",
        "model-00001-of-00002.safetensors",
        "model-00002-of-00002.safetensors",
        "model-fp8-00001-of-00002.safetensors",
    ]
    index_bf16 = {
        "weight_map": {
            "a": "model-00001-of-00002.safetensors",
            "b": "model-00002-of-00002.safetensors",
        }
    }
    index_fp8 = {
        "metadata": {"format": "fp8"},
        "weight_map": {"a": "model-fp8-00001-of-00002.safetensors"},
    }
    layout, _notes = select_checkpoint_layout(
        sibling_names=siblings,
        index_blobs={
            "model.safetensors.index.json": index_bf16,
            "model.safetensors.index.fp8.json": index_fp8,
        },
        layout_hint="bf16",
    )
    assert layout is not None
    assert len(layout.weight_paths) == 2
    assert layout.duplicate_layouts_detected == ("model.safetensors.index.fp8.json",)


def test_excludes_alternate_subdirectory_supporting_files() -> None:
    siblings = [
        "config.json",
        "tokenizer.json",
        "LICENSE",
        "model.safetensors.index.json",
        "original/model.safetensors.index.json",
        "original/config.json",
        "model-00001-of-00002.safetensors",
        "model-00002-of-00002.safetensors",
        "original/model--00001-of-00002.safetensors",
    ]
    root_index = {
        "weight_map": {
            "a": "model-00001-of-00002.safetensors",
            "b": "model-00002-of-00002.safetensors",
        }
    }
    alt_index = {
        "weight_map": {"a": "original/model--00001-of-00002.safetensors"},
    }
    layout, _ = select_checkpoint_layout(
        sibling_names=siblings,
        index_blobs={
            "model.safetensors.index.json": root_index,
            "original/model.safetensors.index.json": alt_index,
        },
        layout_hint="native",
    )
    assert layout is not None
    assert "original/config.json" not in layout.supporting_paths


def test_prefers_model_safetensors_index_over_consolidated() -> None:
    siblings = [
        "config.json",
        "tokenizer.json",
        "model.safetensors.index.json",
        "consolidated.safetensors.index.json",
        "model-00001-of-00003.safetensors",
        "model-00002-of-00003.safetensors",
        "model-00003-of-00003.safetensors",
        "consolidated-00001-of-00007.safetensors",
    ]
    hf_index = {
        "weight_map": {
            "a": "model-00001-of-00003.safetensors",
            "b": "model-00002-of-00003.safetensors",
            "c": "model-00003-of-00003.safetensors",
        }
    }
    consolidated_index = {
        "weight_map": {"a": "consolidated-00001-of-00007.safetensors"},
    }
    layout, _ = select_checkpoint_layout(
        sibling_names=siblings,
        index_blobs={
            "model.safetensors.index.json": hf_index,
            "consolidated.safetensors.index.json": consolidated_index,
        },
        layout_hint="native",
    )
    assert layout is not None
    assert layout.layout_id == "model.safetensors.index.json"
    assert len(layout.weight_paths) == 3


def test_includes_devstral_publisher_prompt_files_as_supporting() -> None:
    siblings = [
        "config.json",
        "tokenizer.json",
        "model.safetensors.index.json",
        "CHAT_SYSTEM_PROMPT.txt",
        "VIBE_SYSTEM_PROMPT.txt",
        "model-00001-of-00027.safetensors",
        "model-00002-of-00027.safetensors",
    ]
    index = {
        "weight_map": {
            "a": "model-00001-of-00027.safetensors",
            "b": "model-00002-of-00027.safetensors",
        }
    }
    layout, _ = select_checkpoint_layout(
        sibling_names=siblings,
        index_blobs={"model.safetensors.index.json": index},
        layout_hint="native",
    )
    assert layout is not None
    bases = {p.split("/")[-1] for p in layout.supporting_paths}
    assert "CHAT_SYSTEM_PROMPT.txt" in bases
    assert "VIBE_SYSTEM_PROMPT.txt" in bases