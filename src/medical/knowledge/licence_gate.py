"""Licence clearance gate — non-cleared non-commercial sources fail closed on retrieval."""

from __future__ import annotations

from src.medical.knowledge.config import KnowledgeSourceConfig


class KnowledgeLicenceError(PermissionError):
    """Source licence not cleared for the requested use."""


def assert_retrieval_permitted(cfg: KnowledgeSourceConfig, *, commercial: bool = True) -> None:
    """Block retrieval when commercial use is requested but not permitted by licence metadata."""
    if commercial and cfg.commercial_use == "non_commercial" and not cfg.licence_cleared:
        raise KnowledgeLicenceError(
            f"knowledge source {cfg.source_id!r} is non-commercial and licence_cleared=false"
        )
    if commercial and cfg.commercial_use == "requires_licence" and not cfg.licence_cleared:
        raise KnowledgeLicenceError(
            f"knowledge source {cfg.source_id!r} requires licence clearance (licence_cleared=false)"
        )
    if not cfg.licence_cleared and cfg.licence.lower().startswith("non_commercial"):
        raise KnowledgeLicenceError(
            f"knowledge source {cfg.source_id!r} licence {cfg.licence!r} is not cleared for retrieval"
        )
