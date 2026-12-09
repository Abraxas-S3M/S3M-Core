"""Authorization scope for historical MEDX serialization — grants applied at read time."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Dict, Mapping, Optional, Sequence, Set


@dataclass(frozen=True)
class MedxViewerGrants:
    """Current viewer grants; historical replay never elevates revoked access."""

    role: str
    source_ids_allowed: Set[str] = field(default_factory=set)
    denied_source_ids: Set[str] = field(default_factory=set)

    @classmethod
    def from_role(cls, role: str, *, revoked_sources: Optional[Sequence[str]] = None) -> "MedxViewerGrants":
        normalized = (role or "").strip().lower()
        allowed: Set[str] = set()
        denied = {str(s) for s in (revoked_sources or ())}
        if normalized in ("clinician", "medx_demo", "auditor"):
            allowed = {"src-lab", "src-guideline", "src-radiology", "src-vitals"}
        elif normalized == "researcher":
            allowed = {"src-guideline", "src-vitals"}
        return cls(role=normalized, source_ids_allowed=allowed, denied_source_ids=denied)

    def cache_key_fragment(self) -> str:
        payload = {
            "role": self.role,
            "allowed": sorted(self.source_ids_allowed),
            "denied": sorted(self.denied_source_ids),
        }
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:16]


def filter_projection_for_viewer(projection: Mapping[str, Any], grants: MedxViewerGrants) -> Dict[str, Any]:
    """Strip or redact citations the viewer cannot access today while preserving structure."""
    data = dict(projection)
    evidence_out: Dict[str, Any] = {}
    for eid, passage in (projection.get("evidence") or {}).items():
        if not isinstance(passage, dict):
            continue
        source_id = str(passage.get("source_id") or "")
        if source_id in grants.denied_source_ids or (
            grants.source_ids_allowed and source_id not in grants.source_ids_allowed
        ):
            evidence_out[eid] = {
                "evidence_id": eid,
                "revision_id": passage.get("revision_id"),
                "redacted": True,
                "redaction_reason": "source_access_revoked",
            }
        else:
            evidence_out[eid] = passage
    data["evidence"] = evidence_out
    data["authorization_scope"] = {
        "role": grants.role,
        "sources_visible": sorted(
            {
                str(p.get("source_id"))
                for p in evidence_out.values()
                if isinstance(p, dict) and not p.get("redacted")
            }
        ),
    }
    return data