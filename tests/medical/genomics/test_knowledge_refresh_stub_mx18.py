"""MX-18 — knowledge refresh port fails closed until MX-05 is merged."""

from __future__ import annotations

import pytest

from src.medical.genomics.knowledge_refresh import (
    KnowledgeRefreshUnavailableError,
    StubKnowledgeRefreshPort,
    get_knowledge_refresh_port,
)


def test_stub_knowledge_refresh_fails_closed() -> None:
    port = StubKnowledgeRefreshPort()
    with pytest.raises(KnowledgeRefreshUnavailableError):
        port.pull_clinvar_or_clingen_release(source_id="clinvar")


def test_get_knowledge_refresh_port_returns_stub_without_mx05() -> None:
    port = get_knowledge_refresh_port()
    with pytest.raises(KnowledgeRefreshUnavailableError):
        port.pull_clinvar_or_clingen_release(source_id="clingen")
