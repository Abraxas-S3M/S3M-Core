"""Disease ontology knowledge connectors (MX-52)."""

from src.medical.disease_knowledge.connectors.registry import import_connectors, register_connector

__all__ = ["register_connector", "import_connectors"]
