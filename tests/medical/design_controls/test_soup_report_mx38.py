"""MX-38 SOUP report offline generation."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

_REPO = Path(__file__).resolve().parents[3]


def test_soup_report_writes_markdown(tmp_path: Path) -> None:
    sbom = _REPO / "fixtures" / "medical" / "design_controls" / "minimal_cyclonedx.json"
    out = tmp_path / "SOUP.md"
    proc = subprocess.run(
        [
            sys.executable,
            str(_REPO / "scripts" / "medical" / "soup_report.py"),
            "--sbom",
            str(sbom),
            "--out",
            str(out),
        ],
        cwd=_REPO,
        env={**dict(**__import__("os").environ), "PYTHONPATH": str(_REPO)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    text = out.read_text(encoding="utf-8")
    assert "pytest" in text
    assert "medx_sources" in text or "Pinned upstream" in text
