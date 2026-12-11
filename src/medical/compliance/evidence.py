"""Resolve compliance evidence pointers to files and pytest cases in-repo."""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass
from pathlib import Path

_TEST_REF = re.compile(r"^(?P<path>.+\.py)(?:::(?P<test>.+))?$")


@dataclass(frozen=True)
class EvidenceResolution:
    """Outcome of resolving one evidence pointer against the repository tree."""

    ok: bool
    detail: str


def _test_names_in_file(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return {
        node.name
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_")
    }


def resolve_evidence_pointer(repo_root: Path, pointer: dict) -> EvidenceResolution:
    """Validate a single evidence entry from ``compliance_controls.yaml``."""
    kind = str(pointer.get("type", "file")).strip().lower()
    ref = pointer.get("ref") or pointer.get("path")
    if not ref or not isinstance(ref, str):
        return EvidenceResolution(False, "missing ref/path")

    ref = ref.strip()
    if kind in {"file", "config", "doc"}:
        target = (repo_root / ref).resolve()
        try:
            target.relative_to(repo_root.resolve())
        except ValueError:
            return EvidenceResolution(False, f"path escapes repo: {ref}")
        if target.is_file():
            return EvidenceResolution(True, ref)
        return EvidenceResolution(False, f"missing file: {ref}")

    if kind == "test":
        match = _TEST_REF.match(ref)
        if not match:
            return EvidenceResolution(False, f"invalid test ref: {ref}")
        rel = match.group("path")
        test_name = match.group("test")
        target = (repo_root / rel).resolve()
        try:
            target.relative_to(repo_root.resolve())
        except ValueError:
            return EvidenceResolution(False, f"path escapes repo: {rel}")
        if not target.is_file():
            return EvidenceResolution(False, f"missing test file: {rel}")
        if test_name:
            names = _test_names_in_file(target)
            if test_name not in names:
                return EvidenceResolution(False, f"test {test_name} not in {rel}")
        return EvidenceResolution(True, ref)

    return EvidenceResolution(False, f"unknown evidence type: {kind}")
