"""Tiered integrative knowledge store — botanicals, supplements, traditional systems (MX-50)."""

from src.medical.integrative.knowledge.service import (
    IntegrativeKnowledgeService,
    get_integrative_knowledge_service,
    reset_integrative_knowledge_for_tests,
)

__all__ = [
    "IntegrativeKnowledgeService",
    "get_integrative_knowledge_service",
    "reset_integrative_knowledge_for_tests",
]
