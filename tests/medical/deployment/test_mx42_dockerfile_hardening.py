"""MX-42 hardened MEDX Dockerfile lint checks."""

from __future__ import annotations

import re
from pathlib import Path

_DOCKERFILE = Path("docker/medx/Dockerfile")


def test_medx_dockerfile_non_root_and_no_remote_add() -> None:
    text = _DOCKERFILE.read_text(encoding="utf-8")
    assert re.search(r"(?m)^USER\s+nonroot", text), "Dockerfile must run as non-root"
    assert "ADD http" not in text and "ADD https" not in text
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            continue
        if stripped.upper().startswith("FROM "):
            assert ":latest" not in stripped.lower(), f"avoid latest tag in FROM: {stripped}"
