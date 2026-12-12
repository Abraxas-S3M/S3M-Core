"""MX-42 Helm chart render smoke — skipped when helm CLI absent."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

_CHART = Path("deploy/medx/helm")


@pytest.mark.skipif(shutil.which("helm") is None, reason="helm not installed")
def test_helm_template_renders_synthetic_demo() -> None:
    cmd = [
        "helm",
        "template",
        "medx-test",
        str(_CHART),
        "-f",
        str(_CHART / "values-synthetic_demo.yaml"),
    ]
    completed = subprocess.run(cmd, check=False, capture_output=True, text=True)
    assert completed.returncode == 0, completed.stderr
    assert "kind: Deployment" in completed.stdout
    assert "kind: NetworkPolicy" in completed.stdout
