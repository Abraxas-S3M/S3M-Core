"""MX-49 genomics knowledge connectors parse recorded fixtures."""

from __future__ import annotations

import pytest

from src.medical.knowledge.genomics_query import GenomeBuildMismatchError, parse_build_scoped_query
from src.medical.knowledge.service import KnowledgeService


@pytest.mark.parametrize(
    "source,query,expect_id",
    [
        ("clinvar", "build:GRCh38|variant:NM_000152.3:c.1318G>A", "VCV0001234567"),
        ("clingen", "build:GRCh38|gene:PAH", "PAH"),
        ("gnomad", "build:GRCh38|variant:1-12345-G-A", "1-12345-G-A"),
        ("civic", "build:GRCh38|BRAF V600E", "9999"),
        ("ensembl_vep", "build:GRCh38|variant:NM_000152.3:c.1318G>A", "NM_000152.3:c.1318G>A"),
        ("cpic", "CYP2C19", "CYP2C19"),
        ("open_targets", "BRAF", "ENSG00000198763"),
        ("gwas_catalog", "build:GRCh38|38123456", "GCST000001"),
        ("pgs_catalog", "melanoma", "PGS000001"),
    ],
)
def test_genomics_connector_fixture_roundtrip(
    knowledge_service: KnowledgeService,
    source: str,
    query: str,
    expect_id: str,
) -> None:
    out = knowledge_service.search(source, query)
    assert out["licence"]
    ids = [r["record_id"] for r in out["results"]]
    assert expect_id in ids
    row = next(r for r in out["results"] if r["record_id"] == expect_id)
    assert row.get("content_sha256")
    assert row.get("url")


def test_variant_query_requires_build() -> None:
    with pytest.raises(ValueError, match="genome build"):
        parse_build_scoped_query("NM_000152.3:c.1318G>A")


def test_build_mismatch_detected() -> None:
    scoped = parse_build_scoped_query("build:GRCh37|variant:test")
    with pytest.raises(GenomeBuildMismatchError):
        from src.medical.knowledge.connectors.genomics_mx49 import assert_build_matches

        assert_build_matches(scoped, "GRCh38")
