"""MX-05 knowledge connector hook for ClinVar / ClinGen refresh (interface only until MX-05 merges)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from src.medical.genomics.evidence_foundation.models import CuratedEvidenceRelease


@dataclass(frozen=True)
class KnowledgeRefreshUnavailableError(Exception):
    """Raised when MX-05 knowledge connectors are not deployed on this host."""

    detail: str

    def __str__(self) -> str:
        return self.detail


class CuratedEvidenceRefreshPort(Protocol):
    """Port implemented by MX-05 `src/medical/knowledge/` connectors."""

    def pull_clinvar_or_clingen_release(self, *, source_id: str) -> CuratedEvidenceRelease:
        ...


class StubKnowledgeRefreshPort:
    """Fail closed: public CI must not call external ClinVar/ClinGen endpoints."""

    def pull_clinvar_or_clingen_release(self, *, source_id: str) -> CuratedEvidenceRelease:
        raise KnowledgeRefreshUnavailableError(
            "MX-05 knowledge connectors are not present (missing src/medical/knowledge/ and "
            "configs/medical/medx_knowledge_sources.yaml). Use curated release fixtures or complete MX-05."
        )


def get_knowledge_refresh_port() -> CuratedEvidenceRefreshPort:
    try:
        from src.medical.knowledge.clingen_clinvar import ClinGenClinVarRefresh  # type: ignore[import-not-found]

        return ClinGenClinVarRefresh()
    except ImportError:
        return StubKnowledgeRefreshPort()
