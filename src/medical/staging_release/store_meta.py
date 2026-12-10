"""Per-store release metadata for upgrade gating."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Optional

STORE_META_FILENAME = "staging_release_meta.json"


def read_store_meta(store_dir: Path) -> Optional[Dict[str, Any]]:
    path = store_dir / STORE_META_FILENAME
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def write_store_meta(store_dir: Path, meta: Dict[str, Any]) -> Path:
    store_dir.mkdir(parents=True, exist_ok=True)
    path = store_dir / STORE_META_FILENAME
    path.write_text(json.dumps(meta, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path