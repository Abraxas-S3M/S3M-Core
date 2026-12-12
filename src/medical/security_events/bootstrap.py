"""One-time MEDX security telemetry installation — PHI log scrub and audit subscriber."""

from __future__ import annotations

import threading
from typing import Any, Dict

_installed = threading.Lock()
_done = False


def install_security_telemetry() -> None:
    global _done
    with _installed:
        if _done:
            return
        from src.medical.security_events.logging_filter import install_medx_phi_scrub_filter

        install_medx_phi_scrub_filter()
        _install_audit_subscriber()
        _done = True


def _install_audit_subscriber() -> None:
    import src.medical.platform_hooks as hooks

    if getattr(hooks.append_audit, "_medx_security_wrapped", False):
        return
    original = hooks.append_audit

    def wrapped(domain: str, event: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        result = original(domain, event, payload)
        from src.medical.security_events.integration import emit_from_platform_audit

        emit_from_platform_audit(domain, event, payload, audit_seq=result.get("seq"))
        return result

    wrapped._medx_security_wrapped = True  # type: ignore[attr-defined]
    hooks.append_audit = wrapped  # type: ignore[assignment]
