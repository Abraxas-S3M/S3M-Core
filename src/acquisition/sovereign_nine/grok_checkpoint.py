"""xAI Grok-1 native checkpoint layout (HF ckpt-0/tensor shards, not Safetensors).

Tactical context: Grok-1 publisher artifacts use per-tensor blobs under ckpt-0/;
acquisition must never treat them as Hugging Face safetensors shards.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

from src.acquisition.sovereign_nine.checkpoint_layout import CheckpointLayout

_TENSOR_RE = re.compile(r"^ckpt-0/tensor\d+_\d+$")


@dataclass(frozen=True)
class GrokCheckpointInventory:
    tensor_paths: Tuple[str, ...]
    supporting_paths: Tuple[str, ...]
    layout_id: str = "xai_grok_ckpt_0"
    publisher_revision_label: str = "ckpt-0"


def is_grok_native_repo(sibling_names: Sequence[str]) -> bool:
    return any(_TENSOR_RE.match(str(n)) for n in sibling_names)


def select_grok_checkpoint_layout(
    sibling_names: Sequence[str],
) -> Tuple[Optional[CheckpointLayout], List[str]]:
    """Build a metadata-only layout for xai-org/grok-1 without Safetensors assumptions."""
    reasons: List[str] = []
    names = [str(n) for n in sibling_names if n]
    tensors = tuple(sorted(n for n in names if _TENSOR_RE.match(n)))
    if not tensors:
        reasons.append("grok_native_no_ckpt0_tensors")
        return None, reasons

    supporting = tuple(
        sorted(
            n
            for n in names
            if not _TENSOR_RE.match(n) and n.split("/")[-1] in ("README.md", "RELEASE", "LICENSE", "LICENSE.md")
        )
    )
    reasons.append(f"grok_native_tensor_inventory:{len(tensors)}")
    layout = CheckpointLayout(
        layout_id="xai_grok_ckpt_0",
        precision_hint="bf16",
        weight_paths=tensors,
        supporting_paths=supporting,
        selection_reason="xai_grok_native_ckpt-0_tensors",
    )
    return layout, reasons


def grok_checkpoint_inventory(sibling_names: Sequence[str]) -> Optional[GrokCheckpointInventory]:
    layout, _ = select_grok_checkpoint_layout(sibling_names)
    if layout is None:
        return None
    return GrokCheckpointInventory(
        tensor_paths=layout.weight_paths,
        supporting_paths=layout.supporting_paths,
    )