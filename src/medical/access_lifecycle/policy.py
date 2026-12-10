"""Load synthetic access lifecycle policy — missing file fails closed in production mode."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List

import yaml

_DEFAULT_POLICY = Path("configs/medical/medx_access_lifecycle_policy_v1.yaml")


@lru_cache(maxsize=1)
def load_access_lifecycle_policy() -> Dict[str, Any]:
    override = (os.environ.get("S3M_MEDX_ACCESS_LIFECYCLE_POLICY") or "").strip()
    path = Path(override) if override else _DEFAULT_POLICY
    if not path.is_file():
        if (os.environ.get("S3M_MEDX_ACCESS_LIFECYCLE_STRICT") or "").lower() in {"1", "true", "yes"}:
            raise FileNotFoundError(f"access lifecycle policy missing: {path}")
        return {
            "policy_id": "medx.access_lifecycle.fallback",
            "policy_version": "0",
            "site": {"id": "unknown", "tenant_id": "unknown"},
            "audit": {"reviewer_roles": []},
        }
    with path.open(encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    return data


def policy_version() -> str:
    return str(load_access_lifecycle_policy().get("policy_version") or "0")


def reviewer_actor_ids() -> List[str]:
    audit = load_access_lifecycle_policy().get("audit") or {}
    return [str(a) for a in audit.get("reviewer_roles") or []]