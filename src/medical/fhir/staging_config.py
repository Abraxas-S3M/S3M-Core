"""Load MEDX-local FHIR staging rehearsal profile — synthetic fixture service only."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Mapping, Optional

import yaml

_REPO = Path(__file__).resolve().parents[3]
_STAGING_PATH = _REPO / "configs" / "medical" / "medx_fhir_staging_local.yaml"

# Local rehearsal token placeholder — not a hospital credential; rotated per environment.
_DEFAULT_FIXTURE_BEARER = "medx-local-fixture-rehearsal-v1"


def _load_yaml(path: Path) -> Dict[str, Any]:
    if not path.is_file():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return data if isinstance(data, dict) else {}


@lru_cache(maxsize=1)
def load_fhir_staging_local_config() -> Dict[str, Any]:
    cfg = dict(_load_yaml(_STAGING_PATH))
    override = (os.environ.get("S3M_MEDX_FHIR_STAGING_OPERATIONAL_STATUS") or "").strip()
    if override:
        cfg["operational_status"] = override
    return cfg


def clear_fhir_staging_local_config_cache() -> None:
    load_fhir_staging_local_config.cache_clear()  # type: ignore[attr-defined]


def staging_profile_block() -> Dict[str, Any]:
    cfg = load_fhir_staging_local_config()
    block = cfg.get("pilot") or {}
    return block if isinstance(block, dict) else {}


def connector_enabled() -> bool:
    cfg = load_fhir_staging_local_config()
    if str(cfg.get("operational_status") or "").lower() == "disabled":
        return False
    conn = cfg.get("connector") or {}
    return bool(isinstance(conn, dict) and conn.get("enabled"))


def apply_pilot_database_env(*, force: bool = False) -> Dict[str, str]:
    """Pin isolated SQLite paths for MEDX-local pilot rehearsal."""
    applied: Dict[str, str] = {}
    paths = staging_profile_block().get("isolated_database_paths") or {}
    if not isinstance(paths, dict):
        return applied
    mapping = {
        "fhir_intake_db": "S3M_MEDX_FHIR_INTAKE_DB",
        "fhir_staging_checkpoint_db": "S3M_MEDX_FHIR_STAGING_CHECKPOINT_DB",
        "patient_profile_db": "S3M_MEDX_PROFILE_DB",
        "follow_up_db": "S3M_MEDX_FOLLOW_UP_DB",
        "case_db": "S3M_MEDX_CASE_DB",
        "persistence_db": "MEDX_DB_PATH",
        "change_brief_db": "MEDX_WORKFLOW_DB_PATH",
    }
    for key, env_name in mapping.items():
        rel = paths.get(key)
        if not rel:
            continue
        if not force and os.environ.get(env_name):
            continue
        abs_path = str((_REPO / str(rel)).resolve())
        os.environ[env_name] = abs_path
        applied[env_name] = abs_path
    return applied


def operator_rehearsal_block() -> Dict[str, Any]:
    cfg = load_fhir_staging_local_config()
    block = cfg.get("operator_rehearsal") or {}
    return block if isinstance(block, dict) else {}


def resolve_operator_paths() -> Dict[str, str]:
    """Absolute paths for verified checkpoint and backup staging (synthetic pilot only)."""
    paths: Dict[str, str] = {}
    pilot = staging_profile_block()
    op = operator_rehearsal_block()
    rel_checkpoint = op.get("verified_checkpoint_json")
    rel_backup = op.get("backup_dir")
    tenant = str(pilot.get("site_id") or "site-synthetic-hospital-01")
    if rel_checkpoint:
        paths["verified_checkpoint_json"] = str((_REPO / str(rel_checkpoint)).resolve())
    if rel_backup:
        paths["backup_dir"] = str((_REPO / str(rel_backup)).resolve())
    paths["site_id"] = tenant
    paths["synthetic_tenant_id"] = str(pilot.get("synthetic_tenant_id") or "")
    paths["compatibility_data_version"] = str(op.get("compatibility_data_version") or "")
    return paths


def resolve_fixture_bearer_token(cfg: Optional[Mapping[str, Any]] = None) -> str:
    doc = dict(cfg or load_fhir_staging_local_config())
    override = (os.environ.get("S3M_MEDX_FHIR_FIXTURE_TOKEN") or "").strip()
    if override:
        return override
    auth = ((doc.get("fixture_service") or {}).get("auth") or {})
    ref = str(auth.get("bearer_token_ref") or "")
    if ref == "local_fixture_rehearsal_token":
        return _DEFAULT_FIXTURE_BEARER
    return _DEFAULT_FIXTURE_BEARER


def fixture_auth_expired(cfg: Optional[Mapping[str, Any]] = None) -> bool:
    """Fail-closed when local fixture bearer is past configured expiry (rehearsal hygiene)."""
    from datetime import datetime, timezone

    doc = dict(cfg or load_fhir_staging_local_config())
    auth = ((doc.get("fixture_service") or {}).get("auth") or {})
    raw = str(auth.get("expires_at") or "").strip()
    if not raw:
        return False
    try:
        if raw.endswith("Z"):
            raw = raw.replace("Z", "+00:00")
        expires = datetime.fromisoformat(raw)
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        return datetime.now(timezone.utc) >= expires
    except ValueError:
        return True