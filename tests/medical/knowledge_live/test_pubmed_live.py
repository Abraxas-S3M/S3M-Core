from __future__ import annotations

import os

import pytest

from src.medical.knowledge import get_knowledge_service
from tests.medical.knowledge_live._contract import assert_shape_matches, load_fixture

pytestmark = [pytest.mark.live_api, pytest.mark.allow_network]


@pytest.mark.skipif(os.environ.get("S3M_MEDX_KNOWLEDGE_LIVE") != "1", reason="live egress not enabled")
def test_pubmed_live_contract() -> None:
    svc = get_knowledge_service()
    out = svc.search("pubmed", "diabetes")
    assert out["results"]
    template = load_fixture("pubmed", "esearch.json")
    assert "esearchresult" in template
    first = out["results"][0]
    assert_shape_matches(first, {"record_id": "", "title": "", "payload": {}})
