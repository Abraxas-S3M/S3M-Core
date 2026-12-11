"""OHIF viewer hand-off — study-scoped URL and short-lived HMAC token (synthetic operator boundary)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
from dataclasses import dataclass
from typing import Any, Dict, Mapping, Optional
from urllib.parse import quote, urlencode

from src.medical.imaging.dicomweb import load_imaging_interop_config


@dataclass(frozen=True)
class OhifHandoffConfig:
    viewer_base_url: str
    viewer_path: str = "/viewer"
    token_ttl_seconds: int = 300

    @classmethod
    def from_mapping(cls, row: Mapping[str, Any]) -> "OhifHandoffConfig":
        base = str(row.get("viewer_base_url") or "").rstrip("/")
        if not base:
            raise ValueError("ohif.viewer_base_url required")
        path = str(row.get("viewer_path") or "/viewer")
        if not path.startswith("/"):
            path = "/" + path
        ttl = int(row.get("token_ttl_seconds") or 300)
        return cls(viewer_base_url=base, viewer_path=path, token_ttl_seconds=ttl)


def load_ohif_handoff_config(path: Optional[str] = None) -> OhifHandoffConfig:
    from pathlib import Path

    cfg_path = Path(path) if path else None
    raw = load_imaging_interop_config(cfg_path)
    section = raw.get("ohif") or {}
    if not isinstance(section, dict):
        raise ValueError("ohif section must be a mapping")
    return OhifHandoffConfig.from_mapping(section)


@dataclass(frozen=True)
class ViewerHandoffToken:
    token: str
    study_instance_uid: str
    actor_id: str
    expires_at: int
    ttl_seconds: int
    scope: str = "study_view"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "token": self.token,
            "study_instance_uid": self.study_instance_uid,
            "actor_id": self.actor_id,
            "expires_at": self.expires_at,
            "ttl_seconds": self.ttl_seconds,
            "scope": self.scope,
            "draft_notice": "DRAFT — clinician review required",
        }


def _token_secret() -> str:
    # Operator supplies secret at deploy time; synthetic default is non-production only.
    return os.environ.get("S3M_MEDX_IMAGING_VIEWER_TOKEN_SECRET", "synthetic-imaging-viewer-secret")


def issue_viewer_handoff_token(
    *,
    study_instance_uid: str,
    actor_id: str,
    ttl_seconds: Optional[int] = None,
    now: Optional[int] = None,
    secret: Optional[str] = None,
) -> ViewerHandoffToken:
    uid = (study_instance_uid or "").strip()
    actor = (actor_id or "").strip()
    if not uid or not actor:
        raise ValueError("study_instance_uid and actor_id required")
    ttl = int(ttl_seconds or 300)
    exp = int(now or time.time()) + ttl
    payload = {
        "study_instance_uid": uid,
        "actor_id": actor,
        "exp": exp,
        "scope": "study_view",
    }
    body = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    sig = hmac.new((secret or _token_secret()).encode(), body, hashlib.sha256).hexdigest()
    token = base64.urlsafe_b64encode(body).decode().rstrip("=") + "." + sig
    return ViewerHandoffToken(
        token=token,
        study_instance_uid=uid,
        actor_id=actor,
        expires_at=exp,
        ttl_seconds=ttl,
    )


def verify_viewer_handoff_token(
    token: str,
    *,
    study_instance_uid: str,
    now: Optional[int] = None,
    secret: Optional[str] = None,
) -> bool:
    """Fail closed: wrong study scope, expiry, or signature rejects hand-off."""
    try:
        encoded, sig = token.split(".", 1)
        padding = "=" * (-len(encoded) % 4)
        body = base64.urlsafe_b64decode(encoded + padding)
        expected = hmac.new((secret or _token_secret()).encode(), body, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, sig):
            return False
        payload = json.loads(body.decode())
        if payload.get("study_instance_uid") != study_instance_uid:
            return False
        if int(payload.get("exp") or 0) < int(now or time.time()):
            return False
        if payload.get("scope") != "study_view":
            return False
        return True
    except (ValueError, json.JSONDecodeError, TypeError):
        return False


def build_ohif_viewer_url(
    config: OhifHandoffConfig,
    *,
    study_instance_uid: str,
    token: str,
) -> str:
    """OHIF launch URL scopes to a single StudyInstanceUID plus opaque operator token."""
    uid = quote(study_instance_uid, safe="")
    query = urlencode({"StudyInstanceUIDs": uid, "token": token})
    return f"{config.viewer_base_url}{config.viewer_path}?{query}"


def build_authorized_ohif_handoff(
    *,
    study_instance_uid: str,
    actor_id: str,
    config: Optional[OhifHandoffConfig] = None,
    ttl_seconds: Optional[int] = None,
) -> Dict[str, Any]:
    cfg = config or load_ohif_handoff_config()
    issued = issue_viewer_handoff_token(
        study_instance_uid=study_instance_uid,
        actor_id=actor_id,
        ttl_seconds=ttl_seconds or cfg.token_ttl_seconds,
    )
    url = build_ohif_viewer_url(cfg, study_instance_uid=study_instance_uid, token=issued.token)
    return {
        "viewer_url": url,
        "study_instance_uid": study_instance_uid,
        "token": issued.to_dict(),
        "live_connection": False,
        "draft_notice": "DRAFT — clinician review required",
    }
