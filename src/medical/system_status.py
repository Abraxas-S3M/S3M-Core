"""Operator system status snapshot from live flags and deployment profile (MX-55)."""

from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any, Dict, List

from src.medical.deployment.profile import get_deployment_profile
from src.medical.flags import load_medx_engines, medx_inference_enabled
from src.medical.knowledge.module_backend import knowledge_live_egress_permitted
from src.medical.model_gateway.catalog import load_gateway_provider_catalog
from src.medical.telehealth.media import FakeMediaProvider, get_media_provider


def _denylisted_providers() -> List[str]:
    catalog = load_gateway_provider_catalog()
    ids: List[str] = []
    for provider_id, entry in sorted(catalog.providers.items()):
        if entry.denylisted:
            ids.append(str(provider_id))
    return ids


def _media_provider_label() -> str:
    provider = get_media_provider()
    return "fake" if isinstance(provider, FakeMediaProvider) else "livekit"


def build_system_status() -> Dict[str, Any]:
    profile = get_deployment_profile()
    engines = load_medx_engines()
    execution_enabled = bool(engines.get("execution_enabled"))
    version = (os.environ.get("S3M_MEDX_BUILD_VERSION") or "medx-synthetic").strip()
    commit = (os.environ.get("S3M_GIT_COMMIT") or "unknown").strip()
    return {
        "deployment_profile": profile.profile_id,
        "synthetic_only": True,
        "inference": {
            "execution_enabled": execution_enabled,
            "medx_inference_enabled": medx_inference_enabled(),
        },
        "knowledge_live": knowledge_live_egress_permitted(),
        "denylisted_providers": _denylisted_providers(),
        "media_provider": _media_provider_label(),
        "build": {"version": version, "commit": commit},
        "checked_at": datetime.now(timezone.utc).isoformat(),
    }
