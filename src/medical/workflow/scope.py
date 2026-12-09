"""Load JWT actor scope for MEDX workflow — fail closed when actor is not configured."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Optional

import yaml

from src.medical.workflow.principal import MedxWorkflowPrincipal, principal_from_mapping

_REPO = Path(__file__).resolve().parents[3]
_DEFAULT_SCOPE = _REPO / "configs" / "medical" / "medx_workflow_scope.yaml"


@lru_cache(maxsize=1)
def load_workflow_scope(path: Optional[str] = None) -> Dict[str, Any]:
    p = Path(path or _DEFAULT_SCOPE)
    if not p.is_file():
        return {}
    data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    return data if isinstance(data, dict) else {}


def resolve_jwt_principal(sub: str) -> Optional[MedxWorkflowPrincipal]:
    actors = load_workflow_scope().get("actors") or {}
    if not isinstance(actors, dict):
        return None
    mapping = actors.get((sub or "").strip())
    return principal_from_mapping(str(sub).strip(), mapping, auth_source="gui_jwt_scope")