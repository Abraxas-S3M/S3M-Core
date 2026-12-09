"""Load immutable curated evidence release fixtures with digest verification."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Dict

from src.medical.genomics.evidence_foundation.models import CuratedEvidenceRelease

_FIXTURE_ROOT = Path(__file__).resolve().parents[1] / "fixtures" / "synth_curated_panel"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def _canonical_release_dict(data: Dict[str, Any]) -> Dict[str, Any]:
    """Strip volatile envelope fields before content digest check."""
    out = dict(data)
    source = dict(out.get("source") or {})
    if "content_digest_sha256" in source:
        source = {k: v for k, v in source.items() if k != "content_digest_sha256"}
        out["source"] = source
    return out


def verify_content_digest(data: Dict[str, Any]) -> str:
    canonical = json.dumps(_canonical_release_dict(data), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def load_release_fixture(relative_name: str) -> CuratedEvidenceRelease:
    path = _FIXTURE_ROOT / relative_name
    if not path.is_file():
        raise FileNotFoundError(f"missing genomic release fixture: {path}")
    raw_bytes = path.read_bytes()
    file_digest = sha256_bytes(raw_bytes)
    data = json.loads(raw_bytes.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"fixture must be object: {path}")
    expected = str((data.get("source") or {}).get("content_digest_sha256") or "")
    computed = verify_content_digest(data)
    if expected and expected != computed:
        raise ValueError(
            f"content digest mismatch for {relative_name}: expected {expected}, computed {computed}"
        )
    return CuratedEvidenceRelease.from_fixture_dict(
        data,
        fixture_path=str(path),
        fixture_bytes_sha256=file_digest,
    )


def fixture_catalog() -> Dict[str, str]:
    """Return relative fixture name -> file bytes sha256 for acceptance documentation."""
    out: Dict[str, str] = {}
    for path in sorted(_FIXTURE_ROOT.glob("*.json")):
        out[path.name] = sha256_file(path)
    return out