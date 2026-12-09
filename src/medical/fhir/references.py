"""Bundle-local FHIR reference resolution for MEDX intake — no outbound clinical fetch."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Dict, Mapping, MutableMapping, Optional, Set, Tuple

# Version-specific history bindings pin an immutable revision (Medplum/HAPI R4 pattern).
_HISTORY_REF_RE = re.compile(
    r"^(?P<rtype>[A-Za-z]+)/(?P<rid>[^/_]+)/_history/(?P<vid>[^/]+)$"
)
_RELATIVE_REF_RE = re.compile(r"^(?P<rtype>[A-Za-z]+)/(?P<rid>[^/]+)$")
_UUID_URN_RE = re.compile(r"^urn:uuid:[0-9a-fA-F-]{36}$")


@dataclass(frozen=True)
class ResolvedReference:
    """A reference that resolved inside the intake Bundle or configured source scope."""

    original: str
    resource_type: str
    resource_id: str
    version_id: Optional[str]
    immutable_revision_key: str
    resolution: str  # bundle_fullurl | bundle_relative | source_scope_relative | inert_external


@dataclass(frozen=True)
class ReferenceIndex:
    """Indexes bundle entries for deterministic local resolution."""

    by_full_url: Mapping[str, Tuple[str, str, Optional[str]]]
    by_type_id: Mapping[Tuple[str, str], Tuple[str, Optional[str]]]
    source_scope_prefix: str

    @classmethod
    def build(
        cls,
        entries: list[Mapping[str, Any]],
        *,
        source_scope_prefix: str,
    ) -> "ReferenceIndex":
        by_full: Dict[str, Tuple[str, str, Optional[str]]] = {}
        by_tid: Dict[Tuple[str, str], Tuple[str, Optional[str]]] = {}
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            resource = entry.get("resource") or {}
            if not isinstance(resource, dict):
                continue
            rtype = str(resource.get("resourceType") or "")
            rid = str(resource.get("id") or "")
            if not rtype or not rid:
                continue
            vid = _version_id(resource)
            full_url = str(entry.get("fullUrl") or "")
            if full_url:
                by_full[full_url] = (rtype, rid, vid)
            by_tid[(rtype, rid)] = (full_url or f"{rtype}/{rid}", vid)
        return cls(
            by_full_url=by_full,
            by_type_id=by_tid,
            source_scope_prefix=source_scope_prefix.rstrip("/"),
        )


def _version_id(resource: Mapping[str, Any]) -> Optional[str]:
    meta = resource.get("meta") or {}
    if isinstance(meta, dict):
        vid = meta.get("versionId")
        if vid is not None and str(vid).strip():
            return str(vid)
    return None


def immutable_revision_key(resource_type: str, resource_id: str, version_id: Optional[str]) -> str:
    """Bind a resource revision for predecessor edges — never sort versionId strings for order."""
    if version_id:
        return f"{resource_type}/{resource_id}/_history/{version_id}"
    return f"{resource_type}/{resource_id}"


def is_external_inert_reference(reference: str) -> bool:
    """HTTP(S) and other absolute URLs are inert: recorded but never fetched during intake."""
    ref = reference.strip()
    if ref.startswith(("http://", "https://", "ftp://")):
        return True
    return False


def resolve_reference(
    reference: str,
    index: ReferenceIndex,
    *,
    allowed_resource_types: Optional[Set[str]] = None,
) -> Optional[ResolvedReference]:
    """Resolve supported urn:uuid, bundle-relative, and source-scoped relative references."""
    ref = str(reference or "").strip()
    if not ref:
        return None
    if is_external_inert_reference(ref):
        return ResolvedReference(
            original=ref,
            resource_type="",
            resource_id="",
            version_id=None,
            immutable_revision_key=ref,
            resolution="inert_external",
        )

    if ref in index.by_full_url:
        rtype, rid, vid = index.by_full_url[ref]
        if allowed_resource_types and rtype not in allowed_resource_types:
            return None
        return ResolvedReference(
            original=ref,
            resource_type=rtype,
            resource_id=rid,
            version_id=vid,
            immutable_revision_key=immutable_revision_key(rtype, rid, vid),
            resolution="bundle_fullurl",
        )

    if _UUID_URN_RE.match(ref) and ref in index.by_full_url:
        rtype, rid, vid = index.by_full_url[ref]
        if allowed_resource_types and rtype not in allowed_resource_types:
            return None
        return ResolvedReference(
            original=ref,
            resource_type=rtype,
            resource_id=rid,
            version_id=vid,
            immutable_revision_key=immutable_revision_key(rtype, rid, vid),
            resolution="bundle_fullurl",
        )

    hist = _HISTORY_REF_RE.match(ref)
    if hist:
        rtype = hist.group("rtype")
        rid = hist.group("rid")
        vid = hist.group("vid")
        if allowed_resource_types and rtype not in allowed_resource_types:
            return None
        if (rtype, rid) not in index.by_type_id:
            return None
        stored_vid = index.by_type_id[(rtype, rid)][1]
        if stored_vid is not None and stored_vid != vid:
            return None
        return ResolvedReference(
            original=ref,
            resource_type=rtype,
            resource_id=rid,
            version_id=vid,
            immutable_revision_key=immutable_revision_key(rtype, rid, vid),
            resolution="bundle_history",
        )

    rel = _RELATIVE_REF_RE.match(ref)
    if rel:
        rtype = rel.group("rtype")
        rid = rel.group("rid")
        if allowed_resource_types and rtype not in allowed_resource_types:
            return None
        scoped = f"{index.source_scope_prefix}/{rtype}/{rid}"
        if ref.startswith(index.source_scope_prefix + "/"):
            if (rtype, rid) not in index.by_type_id:
                return None
            vid = index.by_type_id[(rtype, rid)][1]
            return ResolvedReference(
                original=ref,
                resource_type=rtype,
                resource_id=rid,
                version_id=vid,
                immutable_revision_key=immutable_revision_key(rtype, rid, vid),
                resolution="source_scope_relative",
            )
        if (rtype, rid) in index.by_type_id:
            vid = index.by_type_id[(rtype, rid)][1]
            return ResolvedReference(
                original=ref,
                resource_type=rtype,
                resource_id=rid,
                version_id=vid,
                immutable_revision_key=immutable_revision_key(rtype, rid, vid),
                resolution="bundle_relative",
            )
        _ = scoped  # documented scope prefix for future Medplum staging adapter handoff
    return None


def attach_resolved_subject(
    resource: MutableMapping[str, Any],
    field: str,
    resolved: ResolvedReference,
) -> None:
    resource.setdefault("_medx_intake", {})
    block = resource["_medx_intake"]
    if isinstance(block, dict):
        block[field] = {
            "reference": resolved.original,
            "immutable_revision_key": resolved.immutable_revision_key,
            "resolution": resolved.resolution,
        }