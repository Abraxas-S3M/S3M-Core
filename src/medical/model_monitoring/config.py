"""Load monitoring thresholds — missing config fails closed for enforcement."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any, Dict

import yaml

import os

_DEFAULT_PATH = Path("configs/medical/model_monitoring.yaml")


@lru_cache(maxsize=1)
def load_model_monitoring_config(path: Path | None = None) -> Dict[str, Any]:
    env_path = os.environ.get("S3M_MEDX_MODEL_MONITORING_CONFIG", "").strip()
    cfg_path = path or (Path(env_path) if env_path else _DEFAULT_PATH)
    if not cfg_path.is_file():
        return {}
    doc = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
    return doc if isinstance(doc, dict) else {}


def clear_model_monitoring_config_cache() -> None:
    load_model_monitoring_config.cache_clear()  # type: ignore[attr-defined]
