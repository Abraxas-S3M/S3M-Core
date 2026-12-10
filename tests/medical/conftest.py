"""Shared MEDX pytest fixtures — default posture keeps model execution at zero calls."""

from __future__ import annotations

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