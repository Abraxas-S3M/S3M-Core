"""Literature intelligence orchestration."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional
from uuid import uuid4

from src.medical.literature.answer import assemble_answer
from src.medical.literature.appraise import appraise_records
from src.medical.literature.knowledge_port import KnowledgeConnector, resolve_knowledge_connector
from src.medical.literature.models import (
    LiteratureEvidenceResponse,
    LiteratureQueryRequest,
    LiteratureQueryResponse,
)
from src.medical.literature.retrieve import retrieve_literature
from src.medical.literature.store import LiteratureStore, get_literature_store
from src.medical.platform_hooks import append_audit, require_consent, t
from src.medical.regulatory.basis import basis_for_literature_query
from src.medical.workflow.principal import MedxWorkflowPrincipal


class LiteratureService:
    def __init__(
        self,
        store: LiteratureStore | None = None,
        connector: KnowledgeConnector | None = None,
    ) -> None:
        self._store = store or get_literature_store()
        self._connector = connector or resolve_knowledge_connector()

    @require_consent(category="care_coordination", purpose="literature_intelligence")
    def run_query(
        self,
        req: LiteratureQueryRequest,
        *,
        principal: MedxWorkflowPrincipal | None = None,
        patient_id: str | None = None,
    ) -> LiteratureQueryResponse:
        _ = t("literature.query.banner", locale="en")
        query_text, records = retrieve_literature(req.phs, self._connector)
        retrieved_at = datetime.now(timezone.utc).isoformat()
        route = ", ".join(req.phs.medications + req.phs.supplements) or "clinical context"
        outcome = req.phs.outcome_focus or "patient-relevant outcome"
        population = ", ".join(req.phs.conditions + req.phs.genotype) or "synthetic cohort"
        summaries = appraise_records(
            records,
            route=route,
            outcome=outcome,
            population=population,
            retrieved_at=retrieved_at,
        )
        answer_text, answer_cites = assemble_answer(records, summaries)
        query_id = f"lq-{uuid4().hex[:12]}"
        response = LiteratureQueryResponse(
            query_id=query_id,
            retrieval_refs=[r.ref_id for r in records],
            summaries=summaries,
            answer_text=answer_text,
            answer_citations=answer_cites,
            basis=basis_for_literature_query(
                retrieval_refs=[r.ref_id for r in records],
                answer_citations=answer_cites,
                extraction_method=summaries[0].extraction_method if summaries else "rules",
            ),
        )
        self._store.save_query(response, records)
        append_audit(
            "literature",
            "query_completed",
            {
                "query_id": query_id,
                "patient_id": req.phs.patient_id,
                "search_query": query_text,
                "record_count": len(records),
            },
        )
        return response

    def get_evidence(self, evidence_id: str) -> LiteratureEvidenceResponse:
        bundle = self._store.get_evidence_with_records(evidence_id)
        if bundle is None:
            raise KeyError(evidence_id)
        summary, records = bundle
        return LiteratureEvidenceResponse(
            summary=summary,
            records=records,
            basis=basis_for_literature_query(
                retrieval_refs=[r.ref_id for r in records],
                answer_citations=summary.pmids,
                extraction_method=summary.extraction_method,
            ),
        )


_SERVICE: Optional[LiteratureService] = None


def get_literature_service() -> LiteratureService:
    global _SERVICE
    if _SERVICE is None:
        _SERVICE = LiteratureService()
    return _SERVICE


def reset_literature_service_for_tests() -> None:
    global _SERVICE
    _SERVICE = None
