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
    assert layout.duplicate_layouts_detected