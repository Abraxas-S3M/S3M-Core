"""Pre-visit questionnaire and AI-drafted visit brief (gateway with deterministic fallback)."""

from __future__ import annotations

from typing import Dict, List, Optional
from uuid import uuid4

from src.medical.flags import medx_inference_enabled
from src.medical.telehealth.models import PrevisitQuestionnaire, VisitBriefDraft, VisitRecord, utc_now_iso
from src.medical.telehealth.store import TelehealthStore

_DRAFT_LABEL = "DRAFT — clinician review required"


class PrevisitService:
    def __init__(self, store: TelehealthStore) -> None:
        self._store = store

    def save_questionnaire(self, visit_id: str, responses: Dict[str, str]) -> PrevisitQuestionnaire:
        q = PrevisitQuestionnaire(visit_id=visit_id, responses=responses, completed_at=utc_now_iso())
        self._store.save_previsit(q)
        return q

    def draft_visit_brief(self, visit: VisitRecord) -> VisitBriefDraft:
        citations = list(visit.pet_fact_refs)
        previsit = self._store.get_previsit(visit.visit_id)
        q_summary = ""
        if previsit and previsit.responses:
            q_summary = "; ".join(f"{k}: {v}" for k, v in sorted(previsit.responses.items()))

        if medx_inference_enabled():
            from src.medical.model_gateway.gateway import get_medx_model_gateway
            from src.medical.model_gateway.models import (
                DataClassification,
                GatewayMessage,
                GatewayRequest,
            )

            gw = get_medx_model_gateway()
            req = GatewayRequest(
                request_id=str(uuid4()),
                tenant_id=visit.tenant_id,
                task_id="telehealth_previsit_brief",
                purpose="clinician_previsit_brief",
                data_classification=DataClassification.SYNTHETIC,
                messages=[
                    GatewayMessage(role="system", content="Produce a concise clinician pre-visit brief."),
                    GatewayMessage(
                        role="user",
                        content=f"Patient {visit.patient_id}; questionnaire: {q_summary}; PET refs: {citations}",
                    ),
                ],
                evidence_refs=citations,
                max_output_tokens=512,
            )
            resp = gw.invoke(req)
            summary = resp.content.strip() or _deterministic_brief(visit, q_summary, citations)
            if resp.citations:
                citations = list(dict.fromkeys(citations + resp.citations))
            brief = VisitBriefDraft(
                visit_id=visit.visit_id,
                label=_DRAFT_LABEL,
                summary=summary,
                citations=citations,
                inference_used=resp.status == "ok",
            )
        else:
            brief = VisitBriefDraft(
                visit_id=visit.visit_id,
                label=_DRAFT_LABEL,
                summary=_deterministic_brief(visit, q_summary, citations),
                citations=citations,
                inference_used=False,
            )
        self._store.save_brief(brief)
        return brief

    def get_brief(self, visit_id: str) -> Optional[VisitBriefDraft]:
        return self._store.get_brief(visit_id)


def _deterministic_brief(visit: VisitRecord, questionnaire: str, citations: List[str]) -> str:
    pet = visit.evidence_twin_patient_id or visit.patient_id
    cites = ", ".join(citations) if citations else "none"
    return (
        f"{_DRAFT_LABEL} Synthetic pre-visit brief for {pet}. "
        f"Visit type {visit.visit_type.value}. Questionnaire: {questionnaire or 'not completed'}. "
        f"Evidence Twin fact refs: {cites}."
    )
