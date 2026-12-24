"""Select one complete Hugging Face checkpoint layout per model (no mixed formats)."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

_INDEX_SUFFIXES = (
    "model.safetensors.index.json",
    "pytorch_model.bin.index.json",
    "model.safetensors.index.fp8.json",
)
_WEIGHT_SUFFIXES = (".safetensors", ".bin")
_SHARD_RE = re.compile(r"model-(\d+)-of-(\d+)\.(safetensors|bin)$", re.IGNORECASE)

# Tactical context: publishers sometimes ship BF16, FP8, and NVFP4 trees in one repo;
# acquisition must pick exactly one coherent shard set before counting bytes or transferring.
_PRECISION_TAGS = {
    "bf16": ("bf16",),
    "fp8": ("fp8", "fp8-scaled"),
    "nvfp4": ("nvfp4", "fp4"),
    "mxfp4": ("mxfp4", "fp4"),
    "native": (),
}

_SUPPORTING_GLOBS = (
    "config.json",
    "generation_config.json",
    "tokenizer.json",
    "tokenizer.model",
    "tokenizer_config.json",
    "special_tokens_map.json",
    "processor_config.json",
    "preprocessor_config.json",
    "model.safetensors.index.json",
    "pytorch_model.bin.index.json",
    "chat_template.jinja",
    "SYSTEM_PROMPT.txt",
    "CHAT_SYSTEM_PROMPT.txt",
    "VIBE_SYSTEM_PROMPT.txt",
    "params.json",
    "tekken.json",
    "LICENSE",
    "LICENSE.md",
    "NOTICE",
    "README.md",
)


@dataclass(frozen=True)
class CheckpointLayout:
    layout_id: str
    precision_hint: str
    weight_paths: Tuple[str, ...]
    supporting_paths: Tuple[str, ...]
    duplicate_layouts_detected: Tuple[str, ...] = ()
    selection_reason: str = ""

    @property
    def all_paths(self) -> Tuple[str, ...]:
        return self.weight_paths + self.supporting_paths

    def to_dict(self) -> Dict[str, Any]:
        return {
            "layout_id": self.layout_id,
            "precision_hint": self.precision_hint,
            "weight_shard_count": len(self.weight_paths),
            "supporting_file_count": len(self.supporting_paths),
            "weight_paths": list(self.weight_paths),
            "supporting_paths": list(self.supporting_paths),
            "duplicate_layouts_detected": list(self.duplicate_layouts_detected),
            "selection_reason": self.selection_reason,
        }


def _is_weight_path(name: str) -> bool:
    return name.endswith(_WEIGHT_SUFFIXES) and not name.endswith(".index.json")


def _index_candidates(siblings: Sequence[str]) -> List[str]:
    return [n for n in siblings if n.endswith(_INDEX_SUFFIXES)]


def _parse_index_weight_map(index_blob: Mapping[str, Any]) -> List[str]:
    weight_map = index_blob.get("weight_map") or {}
    if not isinstance(weight_map, dict):
        return []
    shards = sorted({str(v) for v in weight_map.values() if v})
    return shards


def _shard_group_from_names(weight_names: Sequence[str]) -> Optional[CheckpointLayout]:
    shards = [n for n in weight_names if _SHARD_RE.search(n.split("/")[-1])]
    if not shards:
        return None
    totals = set()
    for name in shards:
        m = _SHARD_RE.search(name.split("/")[-1])
        if m:
            totals.add(int(m.group(2)))
    if len(totals) != 1:
        return None
    expected = totals.pop()
    numbered = sorted(shards, key=lambda p: int(_SHARD_RE.search(p.split("/")[-1]).group(1)))  # type: ignore[union-attr]
    if len(numbered) != expected:
        return None
    return CheckpointLayout(
        layout_id=f"implicit_shard_group_{expected}",
        precision_hint="unknown",
        weight_paths=tuple(numbered),
        supporting_paths=(),
        selection_reason="contiguous_model_N_of_M_shards",
    )


def _precision_score(index_name: str, layout_id: str, hint: str) -> int:
    combined = f"{index_name} {layout_id}".lower()
    tags = _PRECISION_TAGS.get(hint.lower(), (hint.lower(),)) if hint else ()
    return sum(1 for tag in tags if tag and tag in combined)


def _standard_index_priority(layout_id: str) -> int:
    """Prefer Hugging Face `model.safetensors.index.json` over publisher consolidated trees."""
    base = layout_id.split("/")[-1]
    if base == "model.safetensors.index.json":
        return 2
    if base.startswith("consolidated.") and base.endswith(".index.json"):
        return -2
    return 0


def _layout_rank_key(layout: CheckpointLayout, hint: str) -> Tuple[int, int, int, str]:
    # Ascending sort: more negative keys win (matches legacy shard/precision ranking).
    return (
        -_standard_index_priority(layout.layout_id),
        -_precision_score(layout.layout_id, layout.layout_id, hint),
        -len(layout.weight_paths),
        layout.layout_id,
    )


def _alternate_layout_dir_prefixes(alternate_layout_ids: Sequence[str]) -> Tuple[str, ...]:
    """Directory prefixes for alternate indexed trees (e.g. original/ for GPT-OSS)."""
    prefixes: List[str] = []
    for layout_id in alternate_layout_ids:
        if "/" in layout_id:
            prefixes.append(f"{layout_id.rsplit('/', 1)[0]}/")
    return tuple(prefixes)


def select_checkpoint_layout(
    *,
    sibling_names: Sequence[str],
    index_blobs: Mapping[str, Mapping[str, Any]],
    layout_hint: str = "native",
) -> Tuple[Optional[CheckpointLayout], List[str]]:
    """Return the selected layout and human-readable selection notes."""
    reasons: List[str] = []
    names = [str(n) for n in sibling_names if n]
    layouts: List[CheckpointLayout] = []

    for index_name, blob in index_blobs.items():
        shards = _parse_index_weight_map(blob)
        if not shards:
            continue
        precision = str(blob.get("metadata", {}).get("format", "") or layout_hint or "unknown").lower()
        layouts.append(
            CheckpointLayout(
                layout_id=index_name,
                precision_hint=precision or layout_hint or "unknown",
                weight_paths=tuple(sorted(shards)),
                supporting_paths=(),
                selection_reason=f"index_file:{index_name}",
            )
        )

    if not layouts:
        implicit = _shard_group_from_names([n for n in names if _is_weight_path(n)])
        if implicit is not None:
            layouts = [implicit]
        else:
            single = tuple(sorted(n for n in names if _is_weight_path(n)))
            if single:
                layouts = [
                    CheckpointLayout(
                        layout_id="monolithic_or_unindexed_weights",
                        precision_hint=layout_hint or "unknown",
                        weight_paths=single,
                        supporting_paths=(),
                        selection_reason="all_weight_files_without_index",
                    )
                ]

    if not layouts:
        reasons.append("no_checkpoint_layout_resolved")
        return None, reasons

    duplicate_ids = tuple(L.layout_id for L in layouts)
    chosen: CheckpointLayout
    if len(layouts) == 1:
        chosen = layouts[0]
        reasons.append("single_layout_in_repo")
    else:
        hint = (layout_hint or "native").lower()
        ranked = sorted(layouts, key=lambda L: _layout_rank_key(L, hint))
        chosen = ranked[0]
        reasons.append(f"selected_among_{len(layouts)}_layouts:hint={hint}")
        if len(ranked) >= 2:
            top = _layout_rank_key(ranked[0], hint)[:3]
            runner = _layout_rank_key(ranked[1], hint)[:3]
            if top == runner:
                reasons.append("ambiguous_layout_selection")

    supporting: List[str] = []
    weight_set = set(chosen.weight_paths)
    others = tuple(l.layout_id for l in layouts if l.layout_id != chosen.layout_id)
    alt_dir_prefixes = _alternate_layout_dir_prefixes(others)
    for name in names:
        if name in weight_set:
            continue
        if any(name.startswith(prefix) for prefix in alt_dir_prefixes):
            continue
        base = name.split("/")[-1]
        if name.endswith(_INDEX_SUFFIXES) and name != chosen.layout_id:
            continue
        if _is_weight_path(name) and name not in weight_set:
            continue
        if base in _SUPPORTING_GLOBS or base.startswith("tokenizer") or base.endswith(".jinja"):
            supporting.append(name)
        elif base in ("LICENSE", "LICENSE.md", "NOTICE", "README.md"):
            supporting.append(name)

    final = CheckpointLayout(
        layout_id=chosen.layout_id,
        precision_hint=chosen.precision_hint,
        weight_paths=chosen.weight_paths,
        supporting_paths=tuple(sorted(set(supporting))),
        duplicate_layouts_detected=others,
        selection_reason=chosen.selection_reason,
    )
    return final, reasons


def load_index_blob(raw: str) -> Mapping[str, Any]:
    try:
        doc = json.loads(raw)
        return doc if isinstance(doc, dict) else {}
    except json.JSONDecodeError:
        return {}