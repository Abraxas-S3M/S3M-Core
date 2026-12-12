"""Rare-disease knowledge store and phenotype similarity for R4 decision support (MX-52)."""

from src.medical.disease_knowledge.service import (
    DiseaseKnowledgeService,
    get_disease_knowledge_service,
)

__all__ = ["DiseaseKnowledgeService", "get_disease_knowledge_service"]
