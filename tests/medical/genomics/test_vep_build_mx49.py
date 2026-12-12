"""MX-49 Ensembl VEP knowledge annotation respects genome build."""

from __future__ import annotations

import pytest

from src.medical.genomics.normalize import GenomeBuild, normalize_variant
from src.medical.knowledge.genomics_query import GenomeBuildMismatchError


def test_vep_annotation_when_enabled(
    knowledge_service,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MEDX_VEP_KNOWLEDGE", "1")
    monkeypatch.setattr(
        "src.medical.knowledge.service.get_knowledge_service",
        lambda: knowledge_service,
    )

    identity = normalize_variant(
        "NM_000152.3:c.1318G>A",
        genome_build=GenomeBuild.GRCH38,
    )
    assert identity.vep_consequence is not None
    assert identity.vep_consequence.get("genome_build") == "GRCh38"
    assert "ensembl_vep" in identity.normalize_backend


def test_build_mismatch_before_vep() -> None:
    with pytest.raises(GenomeBuildMismatchError):
        from src.medical.knowledge.genomics_query import assert_build_matches, parse_build_scoped_query

        scoped = parse_build_scoped_query("build:GRCh37|variant:NM_000152.3:c.1318G>A")
        assert_build_matches(scoped, "GRCh38")
