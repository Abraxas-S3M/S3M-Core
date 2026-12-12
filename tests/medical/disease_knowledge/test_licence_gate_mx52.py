from __future__ import annotations

from src.medical.disease_knowledge.knowledge_config import assert_licence_policy, load_source_fragments


def test_licence_fragments_have_text_and_monarch_disabled() -> None:
    sources = load_source_fragments()
    assert "hpo" in sources
    violations = assert_licence_policy(sources)
    assert violations == []
    assert sources["monarch"].enabled is False
    assert sources["monarch"].commercial_use == "unknown"
