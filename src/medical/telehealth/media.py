"""Media room providers — LiveKit (customer-boundary) and fakes for pytest."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
from dataclasses import dataclass
from typing import Optional, Protocol


@dataclass(frozen=True)
class RoomToken:
    token: str
    room_name: str
    participant_identity: str
    expires_at: int
    ttl_seconds: int


class MediaProvider(Protocol):
    def issue_join_token(
        self,
        *,
        room_name: str,
        participant_identity: str,
        can_publish: bool = True,
        can_subscribe: bool = True,
        ttl_seconds: int = 600,
    ) -> RoomToken:
        ...


class FakeMediaProvider:
    """Deterministic tokens for unit tests — no LiveKit server dependency."""

    def issue_join_token(
        self,
        *,
        room_name: str,
        participant_identity: str,
        can_publish: bool = True,
        can_subscribe: bool = True,
        ttl_seconds: int = 600,
    ) -> RoomToken:
        exp = int(time.time()) + ttl_seconds
        payload = {
            "room": room_name,
            "identity": participant_identity,
            "can_publish": can_publish,
            "can_subscribe": can_subscribe,
            "exp": exp,
        }
        digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
        return RoomToken(
            token=f"fake-{digest}",
            room_name=room_name,
            participant_identity=participant_identity,
            expires_at=exp,
            ttl_seconds=ttl_seconds,
        )


def scoped_room_name(*, tenant_id: str, visit_id: str) -> str:
    """Room names are tenant-scoped to prevent cross-tenant joins."""
    digest = hashlib.sha256(f"{tenant_id}:{visit_id}".encode()).hexdigest()[:12]
    return f"medx-{digest}"


class LiveKitProvider:
    """
    Issues short-lived JWT access tokens for a self-hosted LiveKit server inside the customer boundary.

    LiveKit Cloud BAA covers LiveKit Cloud only — self-hosted servers require customer's own compliance
  boundary; document in deployment runbooks (see docs/medical/intended_use/telehealth.yaml).
    """

    def __init__(
        self,
        *,
        api_key: Optional[str] = None,
        api_secret: Optional[str] = None,
        livekit_url: Optional[str] = None,
    ) -> None:
        self.api_key = api_key or os.environ.get("LIVEKIT_API_KEY", "")
        self.api_secret = api_secret or os.environ.get("LIVEKIT_API_SECRET", "")
        self.livekit_url = livekit_url or os.environ.get("LIVEKIT_URL", "")

    def issue_join_token(
        self,
        *,
        room_name: str,
        participant_identity: str,
        can_publish: bool = True,
        can_subscribe: bool = True,
        ttl_seconds: int = 600,
    ) -> RoomToken:
        if not self.api_key or not self.api_secret:
            raise RuntimeError("livekit_credentials_missing")
        now = int(time.time())
        exp = now + ttl_seconds
        header = {"alg": "HS256", "typ": "JWT"}
        grants = {
            "video": {
                "roomJoin": True,
                "room": room_name,
                "canPublish": can_publish,
                "canSubscribe": can_subscribe,
            }
        }
        payload = {
            "iss": self.api_key,
            "sub": participant_identity,
            "nbf": now,
            "exp": exp,
            "video": grants["video"],
        }

        def b64(data: bytes) -> str:
            return base64.urlsafe_b64encode(data).rstrip(b"=").decode()

        segments = [
            b64(json.dumps(header, separators=(",", ":")).encode()),
            b64(json.dumps(payload, separators=(",", ":")).encode()),
        ]
        signing_input = f"{segments[0]}.{segments[1]}".encode()
        sig = hmac.new(self.api_secret.encode(), signing_input, hashlib.sha256).digest()
        token = f"{segments[0]}.{segments[1]}.{b64(sig)}"
        return RoomToken(
            token=token,
            room_name=room_name,
            participant_identity=participant_identity,
            expires_at=exp,
            ttl_seconds=ttl_seconds,
        )


def get_media_provider() -> MediaProvider:
    if os.environ.get("MEDX_TELEHEALTH_FAKE_MEDIA", "").lower() in {"1", "true", "yes"}:
        return FakeMediaProvider()
    if os.environ.get("LIVEKIT_API_KEY") and os.environ.get("LIVEKIT_API_SECRET"):
        return LiveKitProvider()
    return FakeMediaProvider()
