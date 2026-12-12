"""MX-49 ClinVar / ClinGen knowledge refresh and reclassification detection."""

from __future__ import annotations

import pytest

from src.medical.genomics.knowledge_refresh import GenomicsKnowledgeRefreshPort, get_knowledge_refresh_port
from src.medical.knowledge.service import KnowledgeService


def test_clinvar_fixture_release_no_longer_unavailable(knowledge_service: KnowledgeService) -> None:
    port = GenomicsKnowledgeRefreshPort()
    port._service = knowledge_service  # type: ignore[attr-defined]
    release = port.pull_clinvar_or_clingen_release(source_id="clinvar")
    assert release.source.source_id == "clinvar"
    assert release.assertions
    assert release.assertions[0].classification == "Pathogenic"


def test_clinvar_reclassification_digest_changes(knowledge_service: KnowledgeService) -> None:
    port = GenomicsKnowledgeRefreshPort()
    port._service = knowledge_service  # type: ignore[attr-defined]
    base = port.pull_clinvar_or_clingen_release(source_id="clinvar")
    reclass = port.pull_clinvar_or_clingen_release(
        source_id="clinvar",
        clinvar_query="build:GRCh38|variant:NM_000152.3:c.1318G>A reclass 2026.02",
    )
    assert base.source.content_digest_sha256 != reclass.source.content_digest_sha256
    assert reclass.assertions[0].classification == "Likely pathogenic"


def test_get_port_includes_clingen(knowledge_service: KnowledgeService, monkeypatch: pytest.MonkeyPatch) -> None:
    port = get_knowledge_refresh_port()
    monkeypatch.setattr(port, "_service", knowledge_service)
    release = port.pull_clinvar_or_clingen_release(source_id="clingen")
    assert release.source.source_id == "clingen"
