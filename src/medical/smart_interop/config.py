"""SMART on FHIR + CDS Hooks operator configuration (synthetic rehearsal)."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict

import yaml

_REPO = Path(__file__).resolve().parents[3]
_DEFAULT = _REPO / "configs" / "medical" / "smart_interop.yaml"


def _load_yaml(path: Path) -> Dict[str, Any]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("smart_interop config must be a mapping")
    return raw


@lru_cache(maxsize=1)
def load_smart_interop_config(path: str | None = None) -> Dict[str, Any]:
    cfg_path = Path(path) if path else _DEFAULT
    return _load_yaml(cfg_path)


def cds_jwt_secret() -> str:
    """Shared secret for validating CDS client JWTs — never commit production values."""
    return (os.environ.get("S3M_MEDX_CDS_JWT_SECRET") or "medx-synthetic-cds-jwt-secret-test-only").strip()


def clear_smart_interop_config_cache() -> None:
    load_smart_interop_config.cache_clear()
