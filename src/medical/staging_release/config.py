"""Load MEDX staging release packaging profile."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Tuple

import yaml

_DEFAULT_PROFILE = Path("configs/medical/medx_staging_release.yaml")


def repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


@dataclass(frozen=True)
class StagingReleaseProfile:
    raw: Dict[str, Any]
    profile_path: Path

    @property
    def release_id(self) -> str:
        return str(self.raw["release_id"])

    @property
    def manifest_schema_version(self) -> str:
        return str(self.raw["manifest_schema_version"])

    @property
    def prior_supported_release_ids(self) -> Tuple[str, ...]:
        return tuple(str(x) for x in (self.raw.get("prior_supported_release_ids") or []))

    @property
    def site_policy_paths(self) -> List[Path]:
        root = repo_root()
        return [root / str(p) for p in (self.raw.get("site_policy_files") or [])]

    @property
    def fixture_roots(self) -> List[Path]:
        root = repo_root()
        return [root / str(p) for p in (self.raw.get("fixture_roots") or [])]

    @property
    def excluded_payload_globs(self) -> Tuple[str, ...]:
        return tuple(str(x) for x in (self.raw.get("excluded_from_payload") or []))

    @property
    def required_feature_flags(self) -> Dict[str, str]:
        flags = self.raw.get("required_feature_flags") or {}
        return {str(k): str(v) for k, v in flags.items()}

    @property
    def schema_versions(self) -> Dict[str, Any]:
        return dict(self.raw.get("schema_versions") or {})

    @property
    def dependency_pin_path(self) -> Path:
        rel = str(self.raw.get("dependency_pin_file") or "configs/medical/medx_staging_release_deps.txt")
        return repo_root() / rel

    @property
    def stable_identities(self) -> Dict[str, str]:
        return {str(k): str(v) for k, v in (self.raw.get("stable_recovery_identities") or {}).items()}


@lru_cache(maxsize=4)
def load_staging_release_profile(path: str | None = None) -> StagingReleaseProfile:
    p = Path(path) if path else _DEFAULT_PROFILE
    if not p.is_absolute():
        p = repo_root() / p
    data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ValueError("staging release profile must be a mapping")
    return StagingReleaseProfile(raw=data, profile_path=p)