"""Assemble dated compliance evidence packs for auditor review (MX-46)."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from xml.etree import ElementTree as ET

from src.medical.compliance.evidence import resolve_evidence_pointer
from src.medical.compliance.modules import repo_root
from src.medical.compliance.secrets import CREDENTIAL_PATTERNS

_FRAMEWORK_SELECTORS: dict[str, Callable[[dict[str, Any]], bool]] = {
    "hipaa": lambda c: "hipaa" in str(c.get("framework", "")).lower()
    or str(c.get("framework", "")).startswith("42 CFR"),
    "soc2": lambda c: str(c.get("framework", ""))
    in {
        "HIPAA Security Rule",
        "NIST 800-53/171",
        "MEDX internal",
        "GDPR",
        "NIS2",
    }
    or "access" in str(c.get("title", "")).lower(),
    "hitrust": lambda c: any(
        token in str(c.get("framework", ""))
        for token in ("HIPAA", "NIST", "GDPR", "CMMC", "NCA")
    ),
    "rmf": lambda c: "nist" in str(c.get("framework", "")).lower()
    or str(c.get("framework", "")) == "MEDX internal"
    or "DoD" in str(c.get("framework", "")),
}

_SECRET_FILE_PATTERNS = tuple(pat for _, pat in CREDENTIAL_PATTERNS)


@dataclass(frozen=True)
class PackResult:
    """Paths written for one evidence pack run."""

    output_dir: Path
    zip_path: Path | None
    manifest_path: Path
    control_count: int


def select_controls(controls_doc: dict[str, Any], framework: str) -> list[dict[str, Any]]:
    key = framework.strip().lower()
    if key not in _FRAMEWORK_SELECTORS:
        raise ValueError(f"unsupported framework pack: {framework}")
    fn = _FRAMEWORK_SELECTORS[key]
    return [c for c in controls_doc.get("controls") or [] if isinstance(c, dict) and fn(c)]


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _looks_like_secret_blob(text: str) -> bool:
    for pattern in _SECRET_FILE_PATTERNS:
        if pattern.search(text):
            return True
    return False


def refuse_secret_content(path: Path) -> None:
    """Fail closed if evidence file content matches committed-credential patterns."""
    if path.suffix.lower() in {".png", ".jpg", ".jpeg", ".gif", ".webp", ".gz", ".zip", ".pdf"}:
        return
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return
    if _looks_like_secret_blob(text):
        raise ValueError(f"refusing to pack file with secret-like content: {path}")


def parse_junit_summary(path: Path) -> dict[str, Any]:
    """Summarize a local JUnit XML file without network access."""
    if not path.is_file():
        return {"source": str(path), "present": False}
    root = ET.parse(path).getroot()
    if root.tag == "testsuites":
        suites = list(root.findall("testsuite"))
    elif root.tag == "testsuite":
        suites = [root]
    else:
        return {"source": str(path), "present": True, "error": f"unexpected root tag {root.tag}"}
    total = errors = failures = skipped = 0
    for suite in suites:
        total += int(suite.attrib.get("tests", 0))
        errors += int(suite.attrib.get("errors", 0))
        failures += int(suite.attrib.get("failures", 0))
        skipped += int(suite.attrib.get("skipped", 0))
    return {
        "source": str(path),
        "present": True,
        "tests": total,
        "errors": errors,
        "failures": failures,
        "skipped": skipped,
        "passed": max(0, total - errors - failures - skipped),
    }


def _copy_evidence_files(repo: Path, controls: list[dict[str, Any]], dest: Path) -> list[dict[str, Any]]:
    copied: list[dict[str, Any]] = []
    seen: set[str] = set()
    evidence_root = dest / "evidence"
    evidence_root.mkdir(parents=True, exist_ok=True)
    for ctrl in controls:
        cid = str(ctrl.get("id", ""))
        for item in ctrl.get("evidence") or []:
            if not isinstance(item, dict):
                continue
            resolution = resolve_evidence_pointer(repo, item)
            if not resolution.ok:
                copied.append({"control_id": cid, "ref": item, "error": resolution.detail})
                continue
            ref = str(item.get("ref") or "")
            if ref in seen:
                continue
            seen.add(ref)
            src = repo / ref.split("::", 1)[0]
            refuse_secret_content(src)
            rel_name = re.sub(r"[^A-Za-z0-9._/-]+", "_", ref.split("::", 1)[0])
            target = evidence_root / rel_name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, target)
            copied.append(
                {
                    "control_id": cid,
                    "ref": ref,
                    "sha256": file_sha256(target),
                    "packed_path": str(target.relative_to(dest)),
                }
            )
    return copied


def build_evidence_pack(
    controls_doc: dict[str, Any],
    framework: str,
    *,
    out_parent: Path,
    junit_path: Path | None = None,
    zip_pack: bool = True,
    repo: Path | None = None,
) -> PackResult:
    """Write dated evidence directory (and optional zip) for one framework selector."""
    repo = repo or repo_root()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    pack_dir = out_parent / f"medx-evidence-{framework.lower()}-{stamp}"
    pack_dir.mkdir(parents=True, exist_ok=False)
    controls = select_controls(controls_doc, framework)
    copied = _copy_evidence_files(repo, controls, pack_dir)
    summary = {
        "framework": framework,
        "generated_at": stamp,
        "control_count": len(controls),
        "controls": [
            {
                "id": c.get("id"),
                "status": c.get("status"),
                "framework": c.get("framework"),
                "title": c.get("title"),
            }
            for c in controls
        ],
        "evidence_files": copied,
        "junit": parse_junit_summary(junit_path or (repo / "reports" / "medx-junit.xml")),
    }
    sbom_script = repo / "scripts" / "medical" / "upstream_sbom.py"
    if sbom_script.is_file():
        import subprocess
        import sys

        sbom_out = pack_dir / "upstream_sbom.json"
        subprocess.run(
            [sys.executable, str(sbom_script), "--output", str(sbom_out)],
            cwd=str(repo),
            check=True,
            capture_output=True,
            text=True,
        )
        summary["sbom"] = {"path": "upstream_sbom.json", "sha256": file_sha256(sbom_out)}
    design_dir = repo / "docs" / "medical" / "design_controls"
    if design_dir.is_dir():
        shutil.copytree(design_dir, pack_dir / "design_controls")
        summary["design_controls"] = "design_controls/"
    manifest_path = pack_dir / "manifest.json"
    manifest_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    zip_path: Path | None = None
    if zip_pack:
        zip_path = pack_dir.with_suffix(".zip")
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for file in sorted(pack_dir.rglob("*")):
                if file.is_file():
                    zf.write(file, arcname=str(file.relative_to(pack_dir.parent)))
    return PackResult(pack_dir, zip_path, manifest_path, len(controls))
