"""Versioned browser acceptance report with usability decision register."""

from __future__ import annotations

import json
import platform
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.medical.care_episode_acceptance.constants import (
    ACCEPTANCE_REPORT_SCHEMA,
    CARE_EPISODE_ACCEPTANCE_LABEL,
    RELEASE_CLASSIFICATION,
)
from src.medical.care_episode_acceptance.layout import CareEpisodeAcceptanceLayout


def _git_commit(repo: Path) -> str:
    try:
        out = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True)
        return out.strip()
    except Exception:
        return "unknown"


def _playwright_version() -> Optional[str]:
    try:
        import playwright  # noqa: WPS433

        return getattr(playwright, "__version__", None)
    except Exception:
        return None


def build_acceptance_report(
    *,
    layout: CareEpisodeAcceptanceLayout,
    bootstrap_manifest: Dict[str, Any],
    check_results: List[Dict[str, Any]],
    unresolved: List[Dict[str, str]],
) -> Dict[str, Any]:
    executed_in_browser = [c for c in check_results if c.get("executed_in_browser")]
    passed = [c for c in check_results if c.get("passed")]
    failed = [c for c in check_results if not c.get("passed")]
    dead_ends = [c for c in check_results if c.get("dead_end")]
    workarounds = [c for c in check_results if c.get("manual_workaround")]

    report = {
        "acceptance_report_schema": ACCEPTANCE_REPORT_SCHEMA,
        "synthetic_label": CARE_EPISODE_ACCEPTANCE_LABEL,
        "release_classification": RELEASE_CLASSIFICATION,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "git_commit": _git_commit(Path(__file__).resolve().parents[3]),
        "runtime": {
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            "playwright": _playwright_version(),
        },
        "bootstrap_manifest": bootstrap_manifest,
        "role_scripts_path": str(layout.role_scripts),
        "metrics": {
            "checks_total": len(check_results),
            "checks_passed": len(passed),
            "checks_failed": len(failed),
            "executed_in_browser_count": len(executed_in_browser),
            "expected_actions": sum(int(c.get("expected_actions") or 0) for c in check_results),
            "unexpected_dead_ends": len(dead_ends),
            "manual_workarounds": len(workarounds),
            "completion_rate": (len(passed) / len(check_results)) if check_results else 0.0,
        },
        "checks": check_results,
        "synthetic_evidence_only": True,
        "behaviors_unverified_or_pending_approval": unresolved,
    }
    layout.acceptance_report.parent.mkdir(parents=True, exist_ok=True)
    layout.acceptance_report.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")
    return report