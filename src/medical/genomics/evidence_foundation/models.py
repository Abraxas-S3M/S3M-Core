"""Typed structures for curated genomic evidence releases (synthetic fixtures)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass(frozen=True)
class AssertionReference:
    ref_id: str
    citation: str

    @classmethod
    def from_dict(cls, raw: Dict[str, Any]) -> "AssertionReference":
        return cls(ref_id=str(raw["ref_id"]), citation=str(raw["citation"]))


@dataclass(frozen=True)
class VariantAssertion:
    variant_key: str
    gene_symbol: str
    classification: str
    references: tuple[AssertionReference, ...]
    withdrawn: bool = False
    previous_classification: Optional[str] = None
    conflicts_with_prior: bool = False

    @classmethod
    def from_dict(cls, raw: Dict[str, Any]) -> "VariantAssertion":
        refs = tuple(AssertionReference.from_dict(r) for r in (raw.get("references") or []))
        return cls(
            variant_key=str(raw["variant_key"]),
            gene_symbol=str(raw.get("gene_symbol") or ""),
            classification=str(raw["classification"]),
            references=refs,
            withdrawn=bool(raw.get("withdrawn", False)),
            previous_classification=raw.get("previous_classification"),
            conflicts_with_prior=bool(raw.get("conflicts_with_prior", False)),
        )


@dataclass(frozen=True)
class EvidenceSourceIdentity:
    source_id: str
    source_display_name: str
    release_version: str
    content_digest_sha256: str
    effective_date: str
    release_kind: str

    @classmethod
    def from_dict(cls, raw: Dict[str, Any]) -> "EvidenceSourceIdentity":
        return cls(
            source_id=str(raw["source_id"]),
            source_display_name=str(raw.get("source_display_name") or raw["source_id"]),
            release_version=str(raw["release_version"]),
            content_digest_sha256=str(raw["content_digest_sha256"]),
            effective_date=str(raw["effective_date"]),
            release_kind=str(raw.get("release_kind") or "full"),
        )


@dataclass(frozen=True)
class CuratedEvidenceRelease:
    """Immutable release envelope loaded from fixture bytes."""

    synthetic_label: str
    source: EvidenceSourceIdentity
    receipt_date: str
    assertions: tuple[VariantAssertion, ...]
    fixture_path: str
    fixture_bytes_sha256: str

    @classmethod
    def from_fixture_dict(
        cls,
        data: Dict[str, Any],
        *,
        fixture_path: str,
        fixture_bytes_sha256: str,
    ) -> "CuratedEvidenceRelease":
        source = EvidenceSourceIdentity.from_dict(data["source"])
        receipt = str((data.get("receipt") or {}).get("receipt_date") or data.get("receipt_date") or "")
        assertions = tuple(VariantAssertion.from_dict(a) for a in (data.get("assertions") or []))
        return cls(
            synthetic_label=str(data.get("synthetic_label") or "SYNTHETIC"),
            source=source,
            receipt_date=receipt,
            assertions=assertions,
            fixture_path=fixture_path,
            fixture_bytes_sha256=fixture_bytes_sha256,
        )


@dataclass(frozen=True)
class VerifiedVariantMapping:
    variant_key: str
    gene_symbol: str
    patient_id: Optional[str]
    lab_finding_id: Optional[str]
    lab_report_record_id: Optional[str]
    mapping_verified_by: Optional[str]
    mapping_verified_at: Optional[str]
    requires_manual_mapping: bool = False


@dataclass
class LabVariantInterpretation:
    """Lab-reported interpretation preserved alongside curated assertions."""

    lab_finding_id: str
    patient_id: str
    lab_report_record_id: str
    variant_key: str
    gene_symbol: str
    lab_classification: str
    lab_report_excerpt: str
    reported_at: str
    source_system: str