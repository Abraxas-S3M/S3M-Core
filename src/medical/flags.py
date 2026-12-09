"""MEDX feature flags — inference remains off unless manifest and env both allow."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Optional

import yaml

MEDX_API_FLAG = "S3M_MEDX_API_ENABLED"
MEDX_INFERENCE_FLAG = "S3M_MEDX_INFERENCE_ENABLED"
MEDX_WORKFLOW_FLAG = "S3M_MEDX_WORKFLOW_ENABLED"
_DEFAULT_ENGINES = Path("configs/medical/medx_engines.yaml")


def _env_truthy(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@lru_cache(maxsize=1)
def load_medx_engines(path: Optional[str] = None) -> Dict[str, Any]:
    p = Path(path or _DEFAULT_ENGINES)
    if not p.is_file():
        return {}
    data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    return data if isinstance(data, dict) else {}


def medx_api_enabled() -> bool:
    """Expose read-only synthetic MEDX routes when enabled (default on for isolated demos)."""
    return _env_truthy(MEDX_API_FLAG, default=True)


def medx_workflow_enabled() -> bool:
    """Server-derived MEDX workflow routes; default off until operators enable explicitly."""
    return _env_truthy(MEDX_WORKFLOW_FLAG, default=False)


def medx_inference_enabled(*, engines_path: Optional[str] = None) -> bool:
    """Phase 1: always false unless explicit env AND engines config permit execution."""
    doc = load_medx_engines(engines_path)
    if not bool(doc.get("execution_enabled")):
        return False
    default = False
    flag = doc.get("feature_flag") or {}
    if isinstance(flag, dict):
        default = bool(flag.get("default", False))
        name = str(flag.get("name") or MEDX_INFERENCE_FLAG)
    else:
        name = MEDX_INFERENCE_FLAG
    return _env_truthy(name, default=default)


def execution_allowed_by_manifest(manifest: Dict[str, Any]) -> bool:
    security = manifest.get("security") or {}
    if not isinstance(security, dict):
        return False
    if security.get("allow_model_execution") is True and manifest.get("execution_enabled"):
        return True
    return False