"""MX-05 knowledge connector hook for curated evidence refresh (MX-35)."""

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

_GENOMICS_SOURCES = ("clinpgx",)
_CLINVAR_CLINGEN = frozenset({"clinvar", "clingen"})


@dataclass(frozen=True)
class KnowledgeRefreshUnavailableError(Exception):
    """Raised when requested knowledge connectors are not available on this host."""

    detail: str

    def __str__(self) -> str:
        return self.detail


class CuratedEvidenceRefreshPort(Protocol):
    """Port implemented by MX-05 `src/medical/knowledge/` connectors."""

    def pull_clinvar_or_clingen_release(self, *, source_id: str) -> CuratedEvidenceRelease:
        ...


class StubKnowledgeRefreshPort:
    """Fail closed: default fixture backend and ClinVar/ClinGen without MX-05 sources."""

    def pull_clinvar_or_clingen_release(self, *, source_id: str) -> CuratedEvidenceRelease:
        raise KnowledgeRefreshUnavailableError(
            "Knowledge refresh unavailable (knowledge_backend=fixture or ClinVar/ClinGen not wired). "
            "Use curated release fixtures, set module_backends.genomics.knowledge_backend=live with "
            "S3M_MEDX_KNOWLEDGE_LIVE=1 for ClinPGx gene-drug evidence, or complete ClinVar/ClinGen connectors."
        )


def _utc_date() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


class LiveClinPgxKnowledgeRefreshPort:
    """ClinPGx pharmacogene evidence via KnowledgeService (CC BY-SA 4.0 attribution)."""

    _GENE_QUERIES = ("CYP2C19", "CYP2D6", "CYP3A4", "SLCO1B1")

    def __init__(self) -> None:
        from src.medical.knowledge.service import KnowledgeService

        self._service = KnowledgeService()

    def pull_clinvar_or_clingen_release(self, *, source_id: str) -> CuratedEvidenceRelease:
        sid = source_id.strip().lower()
        if sid in _CLINVAR_CLINGEN:
            raise KnowledgeRefreshUnavailableError(
                f"{source_id} is not an MX-05 knowledge source yet; ClinPGx (clinpgx) is available when "
                "knowledge_backend=live. Follow-up: add ClinVar/ClinGen connectors to medx_knowledge_sources.yaml."
            )
        if sid != "clinpgx":
            raise KnowledgeRefreshUnavailableError(f"unsupported knowledge refresh source_id: {source_id!r}")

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


def get_knowledge_refresh_port() -> CuratedEvidenceRefreshPort:
    mode = resolve_knowledge_backend("genomics", required_sources=_GENOMICS_SOURCES)
    if mode == "live":
        return LiveClinPgxKnowledgeRefreshPort()
    return StubKnowledgeRefreshPort()
