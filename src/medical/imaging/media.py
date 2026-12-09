"""Scoped local retrieval for synthetic imaging media — no outbound PACS calls."""

from __future__ import annotations

import mimetypes
from pathlib import Path
from typing import Optional, Tuple

from src.medical.imaging.access import AccessDecision, unavailable_state, verify_imaging_entity_access
from src.medical.workflow.principal import MedxWorkflowPrincipal

_REPO = Path(__file__).resolve().parents[3]
_DEFAULT_FIXTURE_ROOT = _REPO / "src" / "medical" / "imaging" / "fixtures" / "synthetic_studies"


def fixture_root() -> Path:
    return _DEFAULT_FIXTURE_ROOT


def resolve_media_path(relative_path: str, *, fixture_base: Optional[Path] = None) -> Path:
    base = (fixture_base or fixture_root()).resolve()
    rel = (relative_path or "").strip().lstrip("/")
    if not rel or ".." in rel.split("/"):
        raise ValueError("invalid media relative path")
    candidate = (base / rel).resolve()
    if not str(candidate).startswith(str(base)):
        raise ValueError("path escapes fixture root")
    return candidate


def load_media_bytes(
    *,
    principal: MedxWorkflowPrincipal,
    bound_patient_id: str,
    patient_binding_verified: bool,
    source_system: str,
    relative_path: Optional[str],
    entity_kind: str,
    entity_key: str,
    fixture_base: Optional[Path] = None,
) -> Tuple[Optional[bytes], str, dict]:
    """
    Returns (bytes, content_type, meta).
    meta includes either availability info or reviewable unavailable state.
    """
    access = verify_imaging_entity_access(
        principal=principal,
        bound_patient_id=bound_patient_id,
        patient_binding_verified=patient_binding_verified,
        source_system=source_system,
    )
    if not access.allowed:
        return None, "application/json", unavailable_state(
            entity_kind=entity_kind,
            entity_key=entity_key,
            decision=access,
        )
    if not relative_path:
        return None, "application/json", unavailable_state(
            entity_kind=entity_kind,
            entity_key=entity_key,
            missing_media=True,
        )
    try:
        path = resolve_media_path(relative_path, fixture_base=fixture_base)
    except ValueError:
        return None, "application/json", unavailable_state(
            entity_kind=entity_kind,
            entity_key=entity_key,
            missing_media=True,
        )
    if not path.is_file():
        return None, "application/json", unavailable_state(
            entity_kind=entity_kind,
            entity_key=entity_key,
            missing_media=True,
        )
    content_type, _ = mimetypes.guess_type(str(path))
    if not content_type:
        content_type = "application/octet-stream"
    data = path.read_bytes()
    return (
        data,
        content_type,
        {
            "available": True,
            "entity_kind": entity_kind,
            "entity_key": entity_key,
            "relative_path": relative_path,
            "byte_length": len(data),
            "content_type": content_type,
            "synthetic_label": "SYNTHETIC — NOT FOR CLINICAL USE",
        },
    )