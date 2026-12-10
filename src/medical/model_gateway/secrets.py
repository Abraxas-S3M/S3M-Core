"""MEDX secret retrieval — never log values; fails soft when keys are absent."""

from __future__ import annotations

import os
from typing import Optional


class MedxSecretProvider:
    """Reads MEDX-prefixed credentials from environment or Docker secret mounts."""

    def get(self, key: str) -> Optional[str]:
        """Resolve MEDX_{key} or a key that already starts with MEDX_."""
        env_key = key if key.startswith("MEDX_") else f"MEDX_{key}"
        value = os.environ.get(env_key)
        if value:
            return value
        secret_path = f"/run/secrets/{env_key.lower()}"
        if os.path.exists(secret_path):
            with open(secret_path, encoding="utf-8") as handle:
                return handle.read().strip()
        return None

    def has(self, key: str) -> bool:
        return self.get(key) is not None