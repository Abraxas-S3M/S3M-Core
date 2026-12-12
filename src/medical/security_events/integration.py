"""Map platform signals to OCSF-aligned security events (MX-41 wires identity callbacks here)."""

from __future__ import annotations

from typing import Any, Dict, Optional

from src.medical.security_events.emitter import emit_security_event
from src.medical.security_events.models import (
    EmitSecurityEventRequest,
    SecurityOutcome,
    SecuritySeverity,
)

_GATEWAY_RESIDENCY_REASONS = frozenset(
    {
        "tenant_residency_unknown",
        "tenant_residency_not_subset_of_provider",
    }
)


def emit_from_platform_audit(
    domain: str,
    event: str,
    payload: Dict[str, Any],
    *,
    audit_seq: Optional[int] = None,
) -> None:
    if domain == "crypto" and "rotat" in event:
        _emit(
            category="key_management",
            event_class="key_lifecycle",
            activity=event,
            source_module="crypto",
            severity=SecuritySeverity.MEDIUM,
            metadata={"audit_seq": audit_seq, **payload},
        )
    if domain in {"site_policy", "system", "model_gateway"} and "config" in event:
        _emit(
            category="application_activity",
            event_class="config_change",
            activity=event,
            source_module=domain,
            severity=SecuritySeverity.MEDIUM,
            metadata={"audit_seq": audit_seq, **payload},
        )


def on_consent_denied(
    *,
    actor_id: str,
    patient_ref: str,
    reason: str,
    category: str,
    purpose: str,
    tenant_id: str = "synthetic-tenant",
) -> None:
    _emit(
        category="data_access",
        event_class="consent",
        activity="consent_denied",
        source_module="access_lifecycle",
        actor_id=actor_id,
        patient_ref=patient_ref,
        tenant_id=tenant_id,
        outcome=SecurityOutcome.FAILURE,
        severity=SecuritySeverity.MEDIUM,
        metadata={"reason": reason, "category": category, "purpose": purpose},
    )


def on_model_gateway_blocked(
    *,
    tenant_id: str,
    reason: str,
    request_id: str,
    provider_id: str = "",
    model_id: str = "",
) -> None:
    activity = "gateway_blocked"
    severity = SecuritySeverity.HIGH
    if reason in _GATEWAY_RESIDENCY_REASONS:
        activity = "residency_block"
    _emit(
        category="application_security",
        event_class="model_gateway",
        activity=activity,
        source_module="model_gateway",
        tenant_id=tenant_id,
        outcome=SecurityOutcome.FAILURE,
        severity=severity,
        metadata={
            "reason": reason,
            "request_id": request_id,
            "provider_id": provider_id,
            "model_id": model_id,
        },
    )


def on_identity_auth(
    *,
    activity: str,
    actor_id: str,
    tenant_id: str = "synthetic-tenant",
    success: bool,
    method: str = "synthetic",
) -> None:
    """MX-41 OIDC/SAML/x509/MFA should call this — synthetic routes use it until then."""
    outcome = SecurityOutcome.SUCCESS if success else SecurityOutcome.FAILURE
    severity = SecuritySeverity.LOW if success else SecuritySeverity.MEDIUM
    if activity in {"mfa_failure", "break_glass"}:
        severity = SecuritySeverity.HIGH
    _emit(
        category="iam",
        event_class="authentication",
        activity=activity,
        source_module="identity",
        actor_id=actor_id,
        tenant_id=tenant_id,
        outcome=outcome,
        severity=severity,
        metadata={"method": method},
    )


def on_crypto_key_event(
    *,
    activity: str,
    key_id: str,
    success: bool,
    detail: Optional[str] = None,
) -> None:
    _emit(
        category="key_management",
        event_class="cryptographic_key",
        activity=activity,
        source_module="crypto",
        outcome=SecurityOutcome.SUCCESS if success else SecurityOutcome.FAILURE,
        severity=SecuritySeverity.MEDIUM if success else SecuritySeverity.HIGH,
        metadata={"key_id": key_id, "detail": detail or ""},
    )


def on_residency_block(
    *,
    tenant_id: str,
    reason: str,
    surface: str,
) -> None:
    _emit(
        category="network",
        event_class="egress_control",
        activity="residency_block",
        source_module="residency",
        tenant_id=tenant_id,
        outcome=SecurityOutcome.FAILURE,
        severity=SecuritySeverity.HIGH,
        metadata={"reason": reason, "surface": surface},
    )


def _emit(**kwargs: Any) -> None:
    emit_security_event(EmitSecurityEventRequest(**kwargs))
