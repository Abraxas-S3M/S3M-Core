"""Configuration paths for MEDX de-identification (no secrets in repo)."""

from __future__ import annotations

import hashlib
import os
from functools import lru_cache
from pathlib import Path

_CONFIG_ROOT = Path("configs/medical/deid")
FHIR_SAFE_HARBOR_PATH = _CONFIG_ROOT / "fhir_safe_harbor.json"
ARABIC_GAZETTEER_PATH = _CONFIG_ROOT / "arabic_names_gazetteer.txt"
TEXT_DEID_CONFIG_PATH = _CONFIG_ROOT / "medx_text_deid.yaml"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    digest.update(path.read_bytes())
    return digest.hexdigest()


def deid_store_path() -> str:
    override = (os.environ.get("S3M_MEDX_DEID_ATTESTATION_DB") or "").strip()
    if override:
        return override
    parent = Path("data/medical/deid")
    parent.mkdir(parents=True, exist_ok=True)
    return str(parent / "attestations.db")


@lru_cache(maxsize=1)
def arabic_gazetteer_names() -> tuple[str, ...]:
    if not ARABIC_GAZETTEER_PATH.is_file():
        return ()
    lines = []
    for raw in ARABIC_GAZETTEER_PATH.read_text(encoding="utf-8").splitlines():
        name = raw.strip()
        if name and not name.startswith("#"):
            lines.append(name)
    return tuple(lines)
