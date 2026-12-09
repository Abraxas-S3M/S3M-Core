"""Deterministic variant identity matching for supported synthetic germline fixtures."""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Tuple

from src.medical.genomic.models import ReportedVariantIdentity, VariantReferenceContext


@dataclass(frozen=True)
class VariantMatchKey:
    """Matching key includes namespace and reference context — not bare HGVS strings."""

    namespace: str
    reported_variant_id: str
    reference_assembly: str
    transcript_id: str

    def digest(self) -> str:
        parts = (
            self.namespace.strip().lower(),
            self.reported_variant_id.strip().upper(),
            self.reference_assembly.strip().upper(),
            self.transcript_id.strip().upper(),
        )
        return "|".join(parts)


@dataclass(frozen=True)
class MatchDiagnostics:
    confident: bool
    key: Optional[VariantMatchKey]
    missing_fields: Tuple[str, ...]
    reason: str


def missing_reference_fields(reference: VariantReferenceContext) -> List[str]:
    missing: List[str] = []
    if not (reference.reference_assembly or "").strip():
        missing.append("reference_assembly")
    if not (reference.transcript_id or "").strip():
        missing.append("transcript_id")
    return missing


def build_match_key(variant: ReportedVariantIdentity) -> MatchDiagnostics:
    """Fail closed when reference context is incomplete — unresolved entry required."""
    ns = (variant.namespace or "").strip()
    vid = (variant.reported_variant_id or "").strip()
    missing: List[str] = []
    if not ns:
        missing.append("namespace")
    if not vid:
        missing.append("reported_variant_id")
    missing.extend(missing_reference_fields(variant.reference))
    if missing:
        return MatchDiagnostics(
            confident=False,
            key=None,
            missing_fields=tuple(missing),
            reason="insufficient_reference_context",
        )
    key = VariantMatchKey(
        namespace=ns,
        reported_variant_id=vid,
        reference_assembly=str(variant.reference.reference_assembly).strip(),
        transcript_id=str(variant.reference.transcript_id).strip(),
    )
    return MatchDiagnostics(confident=True, key=key, missing_fields=(), reason="ok")


def keys_are_same(a: VariantMatchKey, b: VariantMatchKey) -> bool:
    return a.digest() == b.digest()