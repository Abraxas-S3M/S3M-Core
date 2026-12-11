"""Ambient visit note drafts — SOAP sections with mandatory transcript or Evidence Twin citations."""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Set
from uuid import uuid4

from src.medical.flags import medx_inference_enabled
from src.medical.platform_hooks import append_audit
from src.medical.telehealth.models import (
    CitedStatement,
    SoapSection,
    SOAPSectionName,
    TranscriptSpan,
    VisitNoteDraft,
    VisitRecord,
    VisitTranscript,
    utc_now_iso,
)
from src.medical.telehealth.store import TelehealthStore

_DRAFT_LABEL = "DRAFT — clinician review required"
_SOAP_ORDER: tuple[SOAPSectionName, ...] = ("subjective", "objective", "assessment", "plan")


class VisitNoteDraftService:
    def __init__(self, store: TelehealthStore) -> None:
        self._store = store

    def draft_visit_note(
        self,
        visit: VisitRecord,
        transcript: VisitTranscript,
        *,
        extra_fact_refs: Optional[List[str]] = None,
    ) -> VisitNoteDraft:
        allowed_span_ids = {s.span_id for s in transcript.spans}
        allowed_facts: Set[str] = set(visit.pet_fact_refs)
        if extra_fact_refs:
            allowed_facts.update(extra_fact_refs)

        if medx_inference_enabled():
            sections = self._gateway_soap(visit, transcript, allowed_span_ids, allowed_facts)
            inference_used = True
        else:
            sections = _deterministic_soap(transcript, allowed_facts)
            inference_used = False

        filtered = _filter_sections(sections, allowed_span_ids, allowed_facts)
        note = VisitNoteDraft(
            visit_id=visit.visit_id,
            label=_DRAFT_LABEL,
            sections=filtered,
            inference_used=inference_used,
        )
        self._store.save_visit_note(note)
        append_audit(
            "telehealth",
            "visit_note_drafted",
            {"visit_id": visit.visit_id, "sections": len(note.sections), "inference_used": inference_used},
        )
        return note

    def _gateway_soap(
        self,
        visit: VisitRecord,
        transcript: VisitTranscript,
        allowed_span_ids: Set[str],
        allowed_facts: Set[str],
    ) -> List[SoapSection]:
        from src.medical.model_gateway.gateway import get_medx_model_gateway
        from src.medical.model_gateway.models import DataClassification, GatewayMessage, GatewayRequest

        schema = {
            "type": "object",
            "properties": {
                "sections": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "section": {"type": "string"},
                            "statements": {
                                "type": "array",
                                "items": {
                                    "type": "object",
                                    "properties": {
                                        "text": {"type": "string"},
                                        "transcript_span_ids": {"type": "array", "items": {"type": "string"}},
                                        "evidence_fact_refs": {"type": "array", "items": {"type": "string"}},
                                    },
                                    "required": ["text"],
                                },
                            },
                        },
                        "required": ["section", "statements"],
                    },
                }
            },
            "required": ["sections"],
        }
        span_payload = [s.model_dump() for s in transcript.spans]
        gw = get_medx_model_gateway()
        req = GatewayRequest(
            request_id=str(uuid4()),
            tenant_id=visit.tenant_id,
            task_id="draft_visit_note",
            purpose="clinician_ambient_documentation",
            data_classification=DataClassification.SYNTHETIC,
            messages=[
                GatewayMessage(
                    role="system",
                    content=(
                        "Produce SOAP visit note statements. Each statement must cite transcript_span_ids "
                        "and/or evidence_fact_refs from the provided inputs. Omit unsupported claims."
                    ),
                ),
                GatewayMessage(
                    role="user",
                    content=json.dumps(
                        {
                            "visit_id": visit.visit_id,
                            "transcript_spans": span_payload,
                            "evidence_fact_refs": sorted(allowed_facts),
                        },
                        sort_keys=True,
                    ),
                ),
            ],
            response_schema=schema,
            evidence_refs=sorted(allowed_facts),
            max_output_tokens=2048,
        )
        resp = gw.invoke(req)
        if resp.parsed and isinstance(resp.parsed.get("sections"), list):
            return _parse_sections(resp.parsed["sections"])
        if resp.content:
            try:
                parsed = json.loads(resp.content)
                if isinstance(parsed.get("sections"), list):
                    return _parse_sections(parsed["sections"])
            except json.JSONDecodeError:
                pass
        return _deterministic_soap(transcript, allowed_facts)

    def apply_clinician_edits(self, visit_id: str, edits: Dict[str, str]) -> VisitNoteDraft:
        note = self._store.get_visit_note(visit_id)
        if note is None:
            raise ValueError("visit_note_not_found")
        normalized: Dict[SOAPSectionName, str] = {}
        for key, value in edits.items():
            section = str(key).lower()
            if section in _SOAP_ORDER:
                normalized[section] = value  # type: ignore[assignment]
        note.clinician_edits = {**note.clinician_edits, **normalized}
        self._store.save_visit_note(note)
        append_audit("telehealth", "visit_note_edited", {"visit_id": visit_id, "sections": list(edits.keys())})
        return note

    def clinician_sign_off(self, visit_id: str, *, clinician_id: str) -> VisitNoteDraft:
        note = self._store.get_visit_note(visit_id)
        if note is None:
            raise ValueError("visit_note_not_found")
        note.clinician_signed_off = True
        note.signed_off_by = clinician_id
        note.signed_off_at = utc_now_iso()
        self._store.save_visit_note(note)
        append_audit("telehealth", "visit_note_signed_off", {"visit_id": visit_id, "clinician_id": clinician_id})
        return note

    def get(self, visit_id: str) -> Optional[VisitNoteDraft]:
        return self._store.get_visit_note(visit_id)


def _parse_sections(raw_sections: List[Any]) -> List[SoapSection]:
    out: List[SoapSection] = []
    for item in raw_sections:
        if not isinstance(item, dict):
            continue
        section = str(item.get("section") or "").lower()
        if section not in _SOAP_ORDER:
            continue
        statements_raw = item.get("statements") or []
        statements: List[CitedStatement] = []
        if isinstance(statements_raw, list):
            for stmt in statements_raw:
                if not isinstance(stmt, dict):
                    continue
                text = str(stmt.get("text") or "").strip()
                if not text:
                    continue
                span_ids = [str(x) for x in (stmt.get("transcript_span_ids") or []) if x]
                fact_refs = [str(x) for x in (stmt.get("evidence_fact_refs") or []) if x]
                statements.append(
                    CitedStatement(text=text, transcript_span_ids=span_ids, evidence_fact_refs=fact_refs)
                )
        out.append(SoapSection(section=section, statements=statements))  # type: ignore[arg-type]
    return out


def _statement_supported(
    stmt: CitedStatement,
    allowed_span_ids: Set[str],
    allowed_facts: Set[str],
) -> bool:
    cites_span = bool(stmt.transcript_span_ids) and all(sid in allowed_span_ids for sid in stmt.transcript_span_ids)
    cites_fact = bool(stmt.evidence_fact_refs) and all(fid in allowed_facts for fid in stmt.evidence_fact_refs)
    return cites_span or cites_fact


def _filter_sections(
    sections: List[SoapSection],
    allowed_span_ids: Set[str],
    allowed_facts: Set[str],
) -> List[SoapSection]:
    filtered: List[SoapSection] = []
    for section in sections:
        kept = [
            stmt
            for stmt in section.statements
            if _statement_supported(stmt, allowed_span_ids, allowed_facts)
        ]
        if kept:
            filtered.append(SoapSection(section=section.section, statements=kept))
    return filtered


def validate_citations(note: VisitNoteDraft, transcript: VisitTranscript, allowed_facts: Set[str]) -> bool:
    """Return True when every statement cites valid transcript spans or PET fact refs."""
    span_ids = {s.span_id for s in transcript.spans}
    for section in note.sections:
        for stmt in section.statements:
            if not _statement_supported(stmt, span_ids, allowed_facts):
                return False
    return True


def _deterministic_soap(transcript: VisitTranscript, allowed_facts: Set[str]) -> List[SoapSection]:
    """Inference-off fallback — one cited statement per SOAP block from transcript spans."""
    spans = list(transcript.spans)
    sections: List[SoapSection] = []

    def stmt_from_span(span: TranscriptSpan) -> CitedStatement:
        return CitedStatement(text=span.text, transcript_span_ids=[span.span_id], evidence_fact_refs=[])

    def stmt_from_fact(fact_id: str, template: str) -> CitedStatement:
        return CitedStatement(text=template.format(fact_id=fact_id), evidence_fact_refs=[fact_id], transcript_span_ids=[])

    if spans:
        sections.append(SoapSection(section="subjective", statements=[stmt_from_span(spans[0])]))
        if len(spans) > 1:
            sections.append(SoapSection(section="objective", statements=[stmt_from_span(spans[1])]))
        else:
            sections.append(SoapSection(section="objective", statements=[stmt_from_span(spans[0])]))
    fact = next(iter(sorted(allowed_facts)), None)
    if fact:
        sections.append(
            SoapSection(
                section="assessment",
                statements=[
                    stmt_from_fact(
                        fact,
                        f"{_DRAFT_LABEL} Synthetic assessment anchored to Evidence Twin fact {{fact_id}}.",
                    )
                ],
            )
        )
    else:
        anchor = spans[-1] if spans else None
        if anchor:
            sections.append(SoapSection(section="assessment", statements=[stmt_from_span(anchor)]))

    plan_span = spans[-1] if spans else None
    if plan_span:
        sections.append(
            SoapSection(
                section="plan",
                statements=[
                    CitedStatement(
                        text=f"{_DRAFT_LABEL} Follow-up and regimen per visit discussion (synthetic).",
                        transcript_span_ids=[plan_span.span_id],
                        evidence_fact_refs=[],
                    )
                ],
            )
        )
    return sections
