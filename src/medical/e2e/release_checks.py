"""MX-34 demo release gates — inference remains off; scan for obvious PHI patterns."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import List

from src.medical.flags import load_medx_engines, medx_inference_enabled

# Patterns that must never appear in synthetic MEDX engineering artefacts (heuristic scan).
_PHI_HEURISTICS = (
    re.compile(r"\bMRN\s*[:\s]*\d{6,}\b", re.I),
    re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),  # SSN-shaped
    re.compile(r"\bpatient\s+john\b", re.I),
)


@dataclass
class ReleaseCheckReport:
    passed: bool
    checks: List[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"passed": self.passed, "checks": list(self.checks)}


def run_release_safety_checks(
    *,
    scan_roots: List[Path] | None = None,
) -> ReleaseCheckReport:
    checks: List[dict] = []
    engines = load_medx_engines()
    exec_off = not bool(engines.get("execution_enabled"))
    checks.append(
        {
            "name": "medx_engines_execution_disabled",
            "ok": exec_off,
            "detail": {"execution_enabled": engines.get("execution_enabled")},
        }
    )
    infer_off = not medx_inference_enabled()
    checks.append(
        {
            "name": "medx_inference_enabled_false",
            "ok": infer_off,
            "detail": {"S3M_MEDX_INFERENCE_ENABLED": os.environ.get("S3M_MEDX_INFERENCE_ENABLED")},
        }
    )
    env_infer = os.environ.get("S3M_MEDX_INFERENCE_ENABLED", "").strip().lower()
    checks.append(
        {
            "name": "env_inference_not_forced_on",
            "ok": env_infer not in {"1", "true", "yes", "on"},
            "detail": {"env": env_infer or "(unset)"},
        }
    )

    roots = scan_roots or [
        Path("src/medical/e2e"),
        Path("tests/medical/e2e"),
        Path("docs/medical/DEMO_SCRIPT.md"),
        Path("docs/medical/MX-34_RELEASE_CHECKLIST.md"),
    ]
    hits: List[str] = []
    for root in roots:
        if root.is_file():
            text = root.read_text(encoding="utf-8", errors="replace")
            for pat in _PHI_HEURISTICS:
                if pat.search(text):
                    hits.append(f"{root}:{pat.pattern}")
        elif root.is_dir():
            for path in root.rglob("*"):
                if path.suffix not in {".py", ".md", ".yaml", ".json", ".sh"}:
                    continue
                text = path.read_text(encoding="utf-8", errors="replace")
                for pat in _PHI_HEURISTICS:
                    if pat.search(text):
                        hits.append(f"{path}:{pat.pattern}")
    checks.append({"name": "heuristic_phi_scan_mx34_paths", "ok": not hits, "detail": {"hits": hits}})
    passed = all(c["ok"] for c in checks)
    return ReleaseCheckReport(passed=passed, checks=checks)
