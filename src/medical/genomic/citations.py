"""Resolve statement citations against immutable stored germline report revisions."""

from __future__ import annotations

from typing import Any, Dict, List

from src.medical.genomic.models import StatementCitation
from src.medical.workflow.citation import span_fingerprint, verify_text_span_citation


def resolve_citations(
    storage: Dict[str, Any], citations: List[StatementCitation]
) -> List[Dict[str, Any]]:
    text = str(storage.get("original_report_text") or "")
    resolved: List[Dict[str, Any]] = []
    for cite in citations:
        field = cite.passage_field
        if field != "original_report_text":
            resolved.append(
                {
                    "valid": False,
                    "code": "unsupported_passage_field",
                    "passage_field": field,
                }
            )
            continue
        validation = verify_text_span_citation(
            {"original_report_text": text},
            passage_field="original_report_text",
            start=cite.start,
            end=cite.end,
            claimed_fingerprint=span_fingerprint(text, start=cite.start, end=cite.end),
        )
        resolved.append(
            {
                **validation.to_dict(),
                "passage_field": field,
                "locator": cite.to_dict(),
                "excerpt": validation.resolved_excerpt,
            }
        )
    return resolved