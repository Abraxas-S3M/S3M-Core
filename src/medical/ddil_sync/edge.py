"""Edge deployment profile for disconnected MEDX nodes (MX-29)."""

from __future__ import annotations

from typing import Dict


def edge_deployment_profile() -> Dict[str, str]:
    """S3M CPU runtime + local SQLite — inference only for admitted edge models."""
    return {
        "runtime": "s3m_cpu",
        "data_plane": "local_sqlite",
        "network": "offline_first",
        "inference_policy": "admitted_edge_models_only",
        "draft_notice": "DRAFT — clinician review required",
    }
