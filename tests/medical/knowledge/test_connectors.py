"""Each connector parses its recorded fixture via fixture transport."""

from __future__ import annotations

import pytest

from src.medical.knowledge.service import KnowledgeService


@pytest.mark.parametrize(
    "source,query,expect_id",
    [
        ("pubmed", "diabetes synthetic", "38123456"),
        ("pmc_oa", "PMC1234567", "PMC1234567"),
        ("pubtator3", "38123456", "38123456"),
        ("clinicaltrials_v2", "synthetic", "NCT00000001"),
        ("dailymed", "synthetic drug", "a1111111-1111-1111-1111-111111111111"),
        ("rxnorm", "aspirin", "12345"),
        ("medlineplus_connect", "E11.9", "topic-synthetic-1"),
        ("dsld", "vitamin", "9001"),
        ("usda_fdc", "apple", "170379"),
        ("openfda", "Synthetic", "label-synthetic-1"),
        ("clinpgx", "CYP2C19", "CYP2C19"),
    ],
)
def test_connector_fetch_parses_fixture(
    knowledge_service: KnowledgeService, source: str, query: str, expect_id: str
) -> None:
    out = knowledge_service.search(source, query)
    assert out["licence"]
    assert out["url"]
    ids = [r["record_id"] for r in out["results"]]
    assert expect_id in ids
