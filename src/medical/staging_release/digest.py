"""Content digests for MEDX staging release integrity — fail closed at activation."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def normalize_yaml_bytes(raw: bytes) -> bytes:
    """Strip comments-only lines for stable policy digest across editor variance."""
    lines: List[str] = []
    for line in raw.decode("utf-8").splitlines():
        if line.lstrip().startswith("#"):
            continue
        lines.append(line.rstrip())
    return "\n".join(lines).encode("utf-8")


def policy_digest(policy_paths: Iterable[Path]) -> str:
    """Mission: one digest for site policy set so tampered cohort rules block activation."""
    parts: List[str] = []
    for path in sorted(policy_paths, key=lambda p: p.as_posix()):
        if not path.is_file():
            raise FileNotFoundError(f"site policy missing: {path}")
        parts.append(path.as_posix())
        parts.append(sha256_bytes(normalize_yaml_bytes(path.read_bytes())))
    return sha256_bytes("\n".join(parts).encode("utf-8"))


def fixture_root_digest(roots: Iterable[Path], *, repo_root: Path) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for root in roots:
        if not root.is_dir():
            raise FileNotFoundError(f"fixture root missing: {root}")
        rel = root.relative_to(repo_root).as_posix()
        files = sorted(p for p in root.rglob("*") if p.is_file())
        acc = hashlib.sha256()
        for fp in files:
            acc.update(fp.relative_to(root).as_posix().encode("utf-8"))
            acc.update(b"\0")
            acc.update(fp.read_bytes())
        out[rel] = acc.hexdigest()
    return out


def manifest_signing_digest(manifest_body: Mapping[str, Any]) -> str:
    """Deterministic JSON hash excluding the integrity block itself."""
    clone = json.loads(json.dumps(dict(manifest_body), sort_keys=True))
    integrity = clone.pop("integrity", None)
    if isinstance(integrity, dict):
        integrity = dict(integrity)
        integrity.pop("manifest_sha256", None)
        clone["integrity"] = integrity
    canonical = json.dumps(clone, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return sha256_bytes(canonical)