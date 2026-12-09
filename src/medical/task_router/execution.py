"""Model execution gate — blocked manifests must produce zero runtime weight calls."""

from __future__ import annotations

from threading import Lock
from typing import List

from src.medical.admission import evaluate_model_admission


class ModelExecutionGate:
    """Tracks inference attempts for audit tests; fails closed when admission denies."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._calls: List[str] = []

    def reset(self) -> None:
        with self._lock:
            self._calls.clear()

    @property
    def call_count(self) -> int:
        with self._lock:
            return len(self._calls)

    def attempted_models(self) -> List[str]:
        with self._lock:
            return list(self._calls)

    def try_execute(self, model_id: str) -> bool:
        verdict = evaluate_model_admission(model_id)
        if not verdict.inference_allowed:
            return False
        with self._lock:
            self._calls.append(model_id)
        return True


_GATE = ModelExecutionGate()


def get_model_execution_gate() -> ModelExecutionGate:
    return _GATE