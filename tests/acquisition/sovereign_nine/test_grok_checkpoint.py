"""xAI Grok-1 native checkpoint layout selection."""

from __future__ import annotations

from src.acquisition.sovereign_nine.grok_checkpoint import (
    is_grok_native_repo,
    select_grok_checkpoint_layout,
)


def test_detects_grok_native_siblings() -> None:
    names = ["README.md", "RELEASE", "ckpt-0/tensor00000_000", "ckpt-0/tensor00001_000"]
    assert is_grok_native_repo(names) is True
    layout, notes = select_grok_checkpoint_layout(names)
    assert layout is not None
    assert len(layout.weight_paths) == 2
    assert "grok_native" in notes[0]


def test_rejects_safetensors_only_tree() -> None:
    names = ["model.safetensors.index.json", "model-00001-of-00002.safetensors"]
    assert is_grok_native_repo(names) is False
    layout, _ = select_grok_checkpoint_layout(names)
    assert layout is None