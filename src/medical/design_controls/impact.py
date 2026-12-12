"""Change-impact analysis for design controls (git diff)."""

from __future__ import annotations

import subprocess
from pathlib import Path

from src.medical.design_controls.hazards import hazard_index, load_hazards
from src.medical.design_controls.requirements import load_all_requirements
from src.medical.design_controls.traceability import requirements_touched_by_paths


def git_changed_files(base_ref: str, *, repo: Path) -> list[str]:
    proc = subprocess.run(
        ["git", "diff", "--name-only", f"{base_ref}...HEAD"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        proc = subprocess.run(
            ["git", "diff", "--name-only", base_ref, "HEAD"],
            cwd=repo,
            capture_output=True,
            text=True,
            check=False,
        )
    lines = [ln.strip().replace("\\", "/") for ln in proc.stdout.splitlines() if ln.strip()]
    return lines


def render_change_impact(base_ref: str, *, repo: Path | None = None) -> str:
    root = repo or Path(__file__).resolve().parents[3]
    changed = git_changed_files(base_ref, repo=root)
    req_ids = requirements_touched_by_paths(changed)

    hazard_hits: list[str] = []
    hazards = hazard_index(load_hazards())
    reqs = load_all_requirements()
    req_to_hazards: dict[str, list[str]] = {}
    for _mod, doc in reqs.items():
        for req in doc.get("requirements") or []:
            rid = str(req.get("id", ""))
            for hid in req.get("hazard_ids") or []:
                req_to_hazards.setdefault(rid, []).append(str(hid))

    for rid in req_ids:
        for hid in req_to_hazards.get(rid, []):
            if hid in hazards:
                hazard_hits.append(hid)

    for hid, hazard in hazards.items():
        for ctrl in hazard.get("risk_controls") or []:
            if ctrl in req_ids and hid not in hazard_hits:
                hazard_hits.append(hid)

    lines = [
        f"# Change impact ({base_ref}…HEAD)",
        "",
        "## Changed paths",
        "",
    ]
    for path in changed:
        lines.append(f"- `{path}`")
    lines.extend(["", "## Requirements touched", ""])
    if req_ids:
        for rid in req_ids:
            lines.append(f"- {rid}")
    else:
        lines.append("- (none matched verification paths)")
    lines.extend(["", "## Hazards touched", ""])
    if hazard_hits:
        for hid in sorted(set(hazard_hits)):
            lines.append(f"- {hid}: {hazards[hid].get('hazard')}")
    else:
        lines.append("- (none)")
    lines.append("")
    return "\n".join(lines)
