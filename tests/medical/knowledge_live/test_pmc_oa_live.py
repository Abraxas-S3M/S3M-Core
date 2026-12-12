from __future__ import annotations

import os

import pytest

from src.medical.knowledge import get_knowledge_service

pytestmark = [pytest.mark.live_api, pytest.mark.allow_network]


@pytest.mark.skipif(os.environ.get("S3M_MEDX_KNOWLEDGE_LIVE") != "1", reason="live egress not enabled")
def test_pmc_oa_live_smoke() -> None:
    svc = get_knowledge_service()
    out = svc.search("pmc_oa", "PMC1234567")
    assert out["results"], "no results from pmc_oa"
    first = out["results"][0]
    assert first.get("record_id")
    assert first.get("title")
