"""MX-36 — pilot scorecard smoke pytest runner uses config paths and timeout."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.medical.pilot.scorecard import _run_pytest_medical_smoke, load_pilot_scorecard_smoke_config


def test_load_smoke_config_lists_files() -> None:
    cfg = load_pilot_scorecard_smoke_config()
    assert cfg["test_files"]
    assert cfg["subprocess_timeout_seconds"] == 300


def test_run_pytest_smoke_invokes_subprocess(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    cfg_path = tmp_path / "smoke.yaml"
    cfg_path.write_text(
        "test_files:\n  - tests/medical/test_pilot_rehearsal.py\nsubprocess_timeout_seconds: 42\n",
        encoding="utf-8",
    )
    calls: list[list[str]] = []

    class _Proc:
        returncode = 0
        stdout = "1 passed\n"
        stderr = ""

    def fake_run(cmd, *args, **kwargs):  # type: ignore[no-untyped-def]
        calls.append(list(cmd))
        return _Proc()

    monkeypatch.setattr("src.medical.pilot.scorecard.subprocess.run", fake_run)
    body = _run_pytest_medical_smoke(config_path=cfg_path)
    assert body["passed"] is True
    assert calls
    assert "tests/medical/test_pilot_rehearsal.py" in calls[0]
    assert "not slow and not browser" in calls[0]
    assert body["timeout_seconds"] == 42
