"""Load SIEM export profile — standalone until MX-42 deployment_profiles wires site defaults."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List

import yaml


def _config_path() -> Path:
    override = (os.environ.get("S3M_MEDX_SIEM_CONFIG") or "").strip()
    if override:
        return Path(override)
    return Path("configs/medical/security_siem_export.yaml")


@lru_cache(maxsize=1)
def load_siem_profile(profile: str | None = None) -> Dict[str, Any]:
    path = _config_path()
    if not path.is_file():
        return {"sinks": [{"type": "fake", "enabled": True}]}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    name = profile or (os.environ.get("S3M_MEDX_SIEM_PROFILE") or "").strip() or data.get(
        "default_profile", "synthetic_lab"
    )
    profiles = data.get("profiles") or {}
    entry = profiles.get(name) or profiles.get(data.get("default_profile", "synthetic_lab")) or {}
    sinks: List[Dict[str, Any]] = list(entry.get("sinks") or [])
    return {"profile": name, "sinks": sinks}
