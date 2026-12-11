"""Synthetic channel consent registry — external delivery fails closed without recorded consent."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Set, Tuple


class ConsentRequiredError(PermissionError):
    """Raised when email/sms/push delivery is attempted without patient consent."""


@dataclass(frozen=True)
class ChannelConsentGrant:
    patient_id: str
    category: str
    purpose: str
    channels: Tuple[str, ...]
    granted_at: str


_consent_index: Dict[Tuple[str, str, str], ChannelConsentGrant] = {}


def record_channel_consent(
    *,
    patient_id: str,
    category: str,
    purpose: str,
    channels: Tuple[str, ...],
    granted_at: str,
) -> ChannelConsentGrant:
    pid = (patient_id or "").strip()
    if not pid:
        raise ValueError("patient_id required")
    grant = ChannelConsentGrant(
        patient_id=pid,
        category=(category or "").strip(),
        purpose=(purpose or "").strip(),
        channels=tuple(sorted(set(channels))),
        granted_at=granted_at,
    )
    _consent_index[(pid, grant.category, grant.purpose)] = grant
    return grant


def reset_consent_for_tests() -> None:
    _consent_index.clear()


def assert_channel_consent(*, patient_id: str, category: str, purpose: str) -> ChannelConsentGrant:
    key = ((patient_id or "").strip(), (category or "").strip(), (purpose or "").strip())
    grant = _consent_index.get(key)
    if grant is None:
        raise ConsentRequiredError(
            f"missing consent for patient={patient_id} category={category} purpose={purpose}"
        )
    return grant


def channels_allowed_for_patient(
    *,
    patient_id: str,
    category: str,
    purpose: str,
    requested: Set[str],
) -> Set[str]:
    """Return the subset of requested channels permitted by stored consent."""
    try:
        grant = assert_channel_consent(patient_id=patient_id, category=category, purpose=purpose)
    except ConsentRequiredError:
        return set()
    allowed = set(grant.channels)
    return {ch for ch in requested if ch not in {"email", "sms", "push"} or ch in allowed}
