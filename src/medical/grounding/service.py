"""Grounding orchestration for engines and the clinician ask API."""

from __future__ import annotations

from typing import Optional

from src.medical.grounding.answer import GroundedAnswerService
from src.medical.grounding.models import (
    EvidencePack,
    GroundedAnswerResult,
    GroundingAskRequest,
    GroundingAskResponse,
    GroundingContext,
)
from src.medical.grounding.retriever import EvidenceRetriever
from src.medical.platform_hooks import append_audit, require_consent, t
from src.medical.workflow.principal import MedxWorkflowPrincipal


class GroundingService:
    def __init__(
        self,
        *,
        retriever: Optional[EvidenceRetriever] = None,
        answer_service: Optional[GroundedAnswerService] = None,
    ) -> None:
        self._retriever = retriever or EvidenceRetriever()
        self._answer = answer_service or GroundedAnswerService()

    @require_consent(category="care_coordination", purpose="evidence_grounding")
    def ask(
        self,
        req: GroundingAskRequest,
        *,
        principal: MedxWorkflowPrincipal | None = None,
        patient_ref: str | None = None,
    ) -> GroundingAskResponse:
        _ = principal
        effective_patient = (patient_ref or req.patient_ref).strip()
        _ = t("grounding.ask.banner", locale="en")
        pack = self._retriever.retrieve(req.question, req.context, req.domains)
        answer = self._answer.answer(
            req.question,
            pack,
            tenant_id=req.tenant_id,
            patient_ref=effective_patient,
        )
        append_audit(
            "grounding",
            "ask_completed",
            {
                "patient_ref": effective_patient,
                "domains": req.domains,
                "evidence_count": len(pack.items),
                "abstained": answer.abstained,
            },
        )
        return GroundingAskResponse(pack=pack, answer=answer)

    def ground_question(
        self,
        question: str,
        *,
        context: Optional[GroundingContext] = None,
        domains: Optional[list[str]] = None,
        tenant_id: str = "tenant-alpha-synthetic",
        patient_ref: str = "synthetic-demo",
    ) -> tuple[EvidencePack, GroundedAnswerResult]:
        pack = self._retriever.retrieve(question, context, domains)
        answer = self._answer.answer(question, pack, tenant_id=tenant_id, patient_ref=patient_ref)
        return pack, answer


_SERVICE: Optional[GroundingService] = None


def get_grounding_service() -> GroundingService:
    global _SERVICE
    if _SERVICE is None:
        _SERVICE = GroundingService()
    return _SERVICE


def reset_grounding_service_for_tests() -> None:
    global _SERVICE
    _SERVICE = None
