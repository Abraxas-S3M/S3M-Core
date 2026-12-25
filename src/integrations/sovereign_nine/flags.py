"""Fleet gates for Sovereign Nine active inference (default off)."""

from __future__ import annotations

import os

from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Optional

import yaml

ROUTING_FLAG = "S3M_SOVEREIGN_NINE_ROUTING_ENABLED"
INFERENCE_FLAG = "S3M_SOVEREIGN_NINE_INFERENCE_ENABLED"
_DEFAULT_ACTIVE = Path("configs/sovereign_nine/active_engine_integration.yaml")


def _env_truthy(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@lru_cache(maxsize=1)
def load_active_integration_flags(path: Optional[str] = None) -> Dict[str, Any]:
    doc_path = Path(path or _DEFAULT_ACTIVE)
    if not doc_path.is_file():
        return {}
    data = yaml.safe_load(doc_path.read_text(encoding="utf-8")) or {}
    root = data.get("sovereign_nine_active_integration") or {}
    return root if isinstance(root, dict) else {}


def sovereign_nine_inference_enabled() -> bool:
    """True only when YAML gate is open AND operator sets env (never default on)."""
    root = load_active_integration_flags()
    yaml_allows = not bool(root.get("inference_activation_gate", True))
    if not yaml_allows:
        return False
    return _env_truthy(INFERENCE_FLAG, default=False)


def sovereign_nine_routing_enabled() -> bool:
    """Logical routing to sovereign engines (still requires Cortex admission)."""
    return _env_truthy(ROUTING_FLAG, default=False)