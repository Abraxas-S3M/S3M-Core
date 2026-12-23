"""Non-weight multipart upload probe for vault transfer plumbing."""

from __future__ import annotations

import json
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict

from src.storage.object_storage import ObjectStorageConnector


@dataclass
class MultipartProbeResult:
    remote_key: str
    uploaded: bool
    size_bytes: int
    parts: int
    detail: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "remote_key": self.remote_key,
            "uploaded": self.uploaded,
            "size_bytes": self.size_bytes,
            "parts": self.parts,
            "detail": self.detail,
        }


def run_metadata_multipart_probe(
    connector: ObjectStorageConnector,
    *,
    model_id: str = "gpt_oss_120b",
    root_prefix: str = "s3m-core-models/",
) -> MultipartProbeResult:
    """Upload a tiny JSON manifest via multipart (no model weights)."""
    payload = {
        "probe": "sovereign_nine_multipart",
        "model_id": model_id,
        "quarantine": True,
        "inference": False,
    }
    remote_key = f"{root_prefix.rstrip('/')}/{model_id}/00-manifests/multipart_probe.json"

    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as fh:
        json.dump(payload, fh)
        fh.write("\n")
        local_path = Path(fh.name)

    try:
        # Part size 1 MiB forces multiple parts even for small metadata files.
        result = connector.multipart_upload(local_path, remote_key, part_size_mb=1)
        return MultipartProbeResult(
            remote_key=remote_key,
            uploaded=True,
            size_bytes=int(result.get("size_bytes") or local_path.stat().st_size),
            parts=int(result.get("parts") or 1),
            detail="metadata_multipart_upload_ok",
        )
    finally:
        local_path.unlink(missing_ok=True)