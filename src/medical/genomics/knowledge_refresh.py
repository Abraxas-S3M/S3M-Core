"""MX-05/MX-35/MX-49 knowledge connector hook for curated evidence refresh."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Protocol

from src.medical.genomics.evidence_foundation.models import (
    AssertionReference,
    CuratedEvidenceRelease,
    EvidenceSourceIdentity,
    VariantAssertion,
)
from src.medical.knowledge.module_backend import resolve_knowledge_backend

_GENOMICS_SOURCES = ("clinpgx", "clinvar", "clingen")
_CLINVAR_CLINGEN = frozenset({"clinvar", "clingen"})


@dataclass(frozen=True)
class KnowledgeRefreshUnavailableError(Exception):
    """Raised when requested knowledge connectors are not available on this host."""

    detail: str

    def __str__(self) -> str:
        return self.detail


class CuratedEvidenceRefreshPort(Protocol):
    """Port implemented by ``src/medical/knowledge/`` connectors."""

    def pull_clinvar_or_clingen_release(self, *, source_id: str) -> CuratedEvidenceRelease:
        ...


class StubKnowledgeRefreshPort:
    """Fail closed when configured genomics knowledge sources are missing."""

    def pull_clinvar_or_clingen_release(self, *, source_id: str) -> CuratedEvidenceRelease:
        raise KnowledgeRefreshUnavailableError(
            "Knowledge refresh unavailable (genomics knowledge sources not configured). "
            "Complete ClinVar/ClinGen/ClinPGx connector fragments under knowledge_sources.d/."
        )


def _utc_date() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _release_from_knowledge_rows(
    *,
    source_id: str,
    display_name: str,
    records: list[dict],
    licence: str,
    attribution: str,
    fixture_label: str,
) -> CuratedEvidenceRelease:
    assertions: list[VariantAssertion] = []
    for row in records:
        payload = dict(row.get("payload") or {})
        raw = payload.get("raw") if isinstance(payload.get("raw"), dict) else {}
        genes = raw.get("genes") or payload.get("genes") or []
        gene = ""
        if isinstance(genes, list) and genes:
            first = genes[0]
            if isinstance(first, dict):
                gene = str(first.get("symbol") or "")
        if not gene:
            gene = str(payload.get("gene_validity", {}).get("gene_symbol") or row.get("title") or "")
        variant_key = str(row.get("record_id") or gene or source_id)
        clinical = str(
            payload.get("clinical_significance")
            or payload.get("gene_validity", {}).get("classification")
            or "curated_association"
        )
        ref = AssertionReference(
            ref_id=f"{source_id}:{variant_key}",
            citation=str(row.get("url") or ""),
        )
        assertions.append(
            VariantAssertion(
                variant_key=variant_key,
                gene_symbol=gene or variant_key,
                classification=clinical,
                references=(ref,),
            )
        )

    digest_src = json.dumps(records, sort_keys=True, default=str).encode("utf-8")
    digest = hashlib.sha256(digest_src).hexdigest()
    synthetic_label = f"DRAFT — clinician review required — {display_name} knowledge snapshot"
    if attribution:
        synthetic_label = f"{synthetic_label} ({attribution})"

    source = EvidenceSourceIdentity(
        source_id=source_id,
        source_display_name=display_name,
        release_version=str(records[0].get("source_version") if records else source_id),
        content_digest_sha256=digest,
        effective_date=_utc_date(),
        release_kind="knowledge_snapshot",
    )
    return CuratedEvidenceRelease(
        synthetic_label=synthetic_label,
        source=source,
        receipt_date=_utc_date(),
        assertions=tuple(assertions),
        fixture_path=f"live:{source_id}",
        fixture_bytes_sha256=digest,
    )


class GenomicsKnowledgeRefreshPort:
    """ClinVar, ClinGen, and ClinPGx evidence via KnowledgeService (recorded fixtures in CI)."""

    _CLINVAR_QUERY = "build:GRCh38|variant:NM_000152.3:c.1318G>A"
    _CLINGEN_QUERY = "build:GRCh38|gene:PAH"
    _GENE_QUERIES = ("CYP2C19", "CYP2D6", "CYP3A4", "SLCO1B1")

    def __init__(self) -> None:
        from src.medical.knowledge.service import KnowledgeService

        self._service = KnowledgeService()

    def pull_clinvar_or_clingen_release(
        self,
        *,
        source_id: str,
        clinvar_query: str | None = None,
    ) -> CuratedEvidenceRelease:
        sid = source_id.strip().lower()
        if sid == "clinvar":
            query = clinvar_query or self._CLINVAR_QUERY
            out = self._service.search("clinvar", query)
            records = list(out.get("results") or [])
            attribution = str((records[0].get("payload") or {}).get("attribution") if records else "")
            return _release_from_knowledge_rows(
                source_id="clinvar",
                display_name="ClinVar",
                records=records,
                licence=str(out.get("licence") or ""),
                attribution=attribution,
                fixture_label="clinvar",
            )
        if sid == "clingen":
            out = self._service.search("clingen", self._CLINGEN_QUERY)
            records = list(out.get("results") or [])
            attribution = str((records[0].get("payload") or {}).get("attribution") if records else "")
            return _release_from_knowledge_rows(
                source_id="clingen",
                display_name="ClinGen",
                records=records,
                licence=str(out.get("licence") or ""),
                attribution=attribution,
                fixture_label="clingen",
            )
        if sid == "clinpgx":
            return self._pull_clinpgx()
        raise KnowledgeRefreshUnavailableError(f"unsupported knowledge refresh source_id: {source_id!r}")

    def _pull_clinpgx(self) -> CuratedEvidenceRelease:
        records: list[dict] = []
        licence = ""
        attribution = ""
        for gene in self._GENE_QUERIES:
            out = self._service.search("clinpgx", gene)
            licence = str(out.get("licence") or licence)
            for row in out.get("results") or []:
                payload = dict(row.get("payload") or {})
                attribution = str(payload.get("attribution") or attribution)
                records.append(row)

        assertions: list[VariantAssertion] = []
        for row in records:
            gene = str(row.get("record_id") or row.get("title") or "")
            if not gene:
                continue
            ref = AssertionReference(
                ref_id=f"clinpgx:{gene}",
                citation=str(row.get("url") or f"https://www.clinpgx.org/gene/{gene}"),
            )
            assertions.append(
                VariantAssertion(
                    variant_key=f"{gene}:*",
                    gene_symbol=gene,
                    classification="gene_drug_association",
                    references=(ref,),
                )
            )

        digest_src = json.dumps(records, sort_keys=True, default=str).encode("utf-8")
        digest = hashlib.sha256(digest_src).hexdigest()
        synthetic_label = "DRAFT — clinician review required — ClinPGx pharmacogene snapshot"
        if attribution:
            synthetic_label = f"{synthetic_label} ({attribution})"

        source = EvidenceSourceIdentity(
            source_id="clinpgx",
            source_display_name="ClinPGx / CPIC",
            release_version=records[0].get("source_version") if records else "clinpgx",
            content_digest_sha256=digest,
            effective_date=_utc_date(),
            release_kind="knowledge_snapshot",
        )
        return CuratedEvidenceRelease(
            synthetic_label=synthetic_label,
            source=source,
            receipt_date=_utc_date(),
            assertions=tuple(assertions),
            fixture_path="live:clinpgx",
            fixture_bytes_sha256=digest,
        )


# Backwards compatibility for MX-35 tests naming
LiveClinPgxKnowledgeRefreshPort = GenomicsKnowledgeRefreshPort


def get_knowledge_refresh_port() -> CuratedEvidenceRefreshPort:
    from src.medical.knowledge.config import load_knowledge_config

    cfg = load_knowledge_config()
    if not all(sid in cfg.sources for sid in _GENOMICS_SOURCES):
        return StubKnowledgeRefreshPort()
    resolve_knowledge_backend("genomics", required_sources=_GENOMICS_SOURCES, platform=cfg)
    return GenomicsKnowledgeRefreshPort()
