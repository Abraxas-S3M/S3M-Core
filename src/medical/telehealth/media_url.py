"""Public WSS URL for patient/clinician clients — never commit production secrets."""

from __future__ import annotations

import os


class InvalidLiveKitPublicUrl(ValueError):
    pass


def resolve_livekit_public_wss_url() -> str:
    """Return LIVEKIT_PUBLIC_URL when set; must be wss:// for browser clients."""
    raw = (os.environ.get("LIVEKIT_PUBLIC_URL") or "").strip()
    if not raw:
        return "wss://livekit.example.invalid/synthetic"
    if not raw.startswith("wss://"):
        raise InvalidLiveKitPublicUrl("LIVEKIT_PUBLIC_URL_must_be_wss")
    return raw


def media_provider_name() -> str:
    if os.environ.get("MEDX_TELEHEALTH_FAKE_MEDIA", "").lower() in {"1", "true", "yes"}:
        return "fake"
    if os.environ.get("LIVEKIT_API_KEY") and os.environ.get("LIVEKIT_API_SECRET"):
        return "livekit"
    return "fake"
