"""Shared MEDX pytest fixtures — default posture keeps model execution at zero calls."""

from __future__ import annotations

import logging

import pytest

from src.medical.task_router.execution import get_model_execution_gate


@pytest.fixture(autouse=True)
def _reset_model_execution_gate() -> None:
    gate = get_model_execution_gate()
    gate.reset()
    yield
    assert gate.call_count == 0, (
        f"ModelExecutionGate recorded {gate.call_count} call(s): {gate.attempted_models()}"
    )


@pytest.fixture(scope="session", autouse=True)
def _medx_phi_free_log_session_guard() -> None:
    """Session guard: MEDX log lines must not retain scrubbed synthetic-PHI patterns after MX-43 filter."""
    from src.medical.security_events.bootstrap import install_security_telemetry
    from src.medical.security_events.phi_patterns import contains_unscrubbed_phi

    install_security_telemetry()
    violations: list[tuple[str, str]] = []

    class _PhiGuardHandler(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            msg = record.getMessage()
            for reason in contains_unscrubbed_phi(msg):
                violations.append((record.name, reason))

    handler = _PhiGuardHandler(level=logging.DEBUG)
    logging.getLogger().addHandler(handler)
    yield
    logging.getLogger().removeHandler(handler)
    if violations:
        sample = violations[:8]
        raise AssertionError(f"MEDX logs contained unscrubbed PHI patterns: {sample}")