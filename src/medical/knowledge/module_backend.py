"""Per-module knowledge backend selection (MX-35) — fixture default, live gated on egress ack."""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Literal, Mapping, Optional

import yaml

from src.medical.knowledge.config import KnowledgePlatformConfig, _DEFAULT_PATH, load_knowledge_config

logger = logging.getLogger("s3m.medical.knowledge.module_backend")

KnowledgeBackend = Literal["fixture", "live"]

_MODULE_KEYS = frozenset({"patient_inputs", "literature", "genomics", "interactions", "med_rec"})

_BACKENDS_CACHE: dict[str, KnowledgeBackend] | None = None


def knowledge_live_egress_permitted() -> bool:
    """Operator acknowledgement for outbound public knowledge hosts (see knowledge_smoke.py)."""
    return os.environ.get("S3M_MEDX_KNOWLEDGE_LIVE") == "1"


def _load_backends_doc(path: Path) -> Mapping[str, object]:
    if not path.is_file():
        return {}
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(doc, dict):
        return {}
    raw = doc.get("module_backends") or {}
    return raw if isinstance(raw, dict) else {}


def load_module_backends(path: Optional[Path] = None) -> dict[str, KnowledgeBackend]:
    global _BACKENDS_CACHE
    cfg_path = path or _DEFAULT_PATH
    if path is None and _BACKENDS_CACHE is not None:
        return dict(_BACKENDS_CACHE)
    doc = _load_backends_doc(cfg_path)
    out: dict[str, KnowledgeBackend] = {}
    for key in _MODULE_KEYS:
        block = doc.get(key) if isinstance(doc.get(key), dict) else {}
        mode = str((block or {}).get("knowledge_backend") or "fixture").strip().lower()
        out[key] = "live" if mode == "live" else "fixture"
    if path is None:
        _BACKENDS_CACHE = dict(out)
    return out


def reset_module_backends_cache() -> None:
    global _BACKENDS_CACHE
    _BACKENDS_CACHE = None


def resolve_knowledge_backend(
    module_key: str,
    *,
    required_sources: tuple[str, ...],
    platform: Optional[KnowledgePlatformConfig] = None,
) -> KnowledgeBackend:
    """Honour config ``live`` only when egress is permitted and sources exist."""
    backends = load_module_backends()
    requested = backends.get(module_key, "fixture")
    if requested != "live":
        return "fixture"
    if not knowledge_live_egress_permitted():
        logger.warning(
            "module %s requested knowledge_backend=live but S3M_MEDX_KNOWLEDGE_LIVE!=1; using fixture",
            module_key,
        )
        return "fixture"
    cfg = platform or load_knowledge_config()
    for sid in required_sources:
        if sid not in cfg.sources:
            logger.warning(
                "module %s requested live knowledge but source %s missing; using fixture",
                module_key,
                sid,
            )
            return "fixture"
    return "live"
