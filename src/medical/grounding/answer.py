"""Citation-bound grounded answers — gateway when inference enabled, extractive otherwise."""

from __future__ import annotations

import hashlib
from typing import List, Optional, Set
from uuid import uuid4

from src.medical.flags import medx_inference_enabled
from src.medical.grounding.config import GroundingConfig, load_grounding_config
from src.medical.grounding.models import DRAFT_NOTICE, EvidencePack, GroundedAnswerResult, GroundedClaim
from src.medical.grounding.refs import citation_refs_for_pack
from src.medical.literature.citations import filter_sentences_by_citations
from src.medical.regulatory.basis import basis_for_grounded_answer


class GroundedAnswerService:
    def __init__(self, *, config: Optional[GroundingConfig] = None) -> None:
        self._cfg = config or load_grounding_config()

    def answer(
        self,
        question: str,
        pack: EvidencePack,
        *,
        tenant_id: str = "tenant-alpha-synthetic",
        patient_ref: str = "synthetic-demo",
    ) -> GroundedAnswerResult:
        if not pack.items:
            return self._abstain("insufficient_evidence_empty_pack", pack, extraction_method="none")
        if min(item.tier for item in pack.items) > self._cfg.min_evidence_tier:
            return self._abstain("insufficient_evidence_below_tier", pack, extraction_method="none")

        if medx_inference_enabled():
            gateway_result = self._try_gateway(question, pack, tenant_id=tenant_id, patient_ref=patient_ref)
            if gateway_result is not None:
                return gateway_result

        return self._extractive(question, pack)

    def _abstain(
        self,
        reason: str,
        pack: EvidencePack,
        *,
        extraction_method: str,
    ) -> GroundedAnswerResult:
        basis = basis_for_grounded_answer(
            question=pack.question,
            evidence_refs=pack.refs,
            extraction_method=extraction_method,
            claims=[],
        )
        return GroundedAnswerResult(
            abstained=True,
            abstain_reason=reason,
            claims=[],
            evidence_refs=pack.refs,
            extraction_method=extraction_method,  # type: ignore[arg-type]
            basis=basis,
            draft_notice=DRAFT_NOTICE,
        )

    def _extractive(self, question: str, pack: EvidencePack) -> GroundedAnswerResult:
        claims: List[GroundedClaim] = []
        for item in pack.items[:5]:
            sentence = f"{item.snippet} ({item.citation_ref}; certainty {item.certainty})."
            filtered, cites = filter_sentences_by_citations(sentence, set(pack.citation_refs))
            if filtered:
                claims.append(GroundedClaim(text=filtered, citations=cites))

        if not claims:
            return self._abstain("insufficient_evidence_no_cited_claims", pack, extraction_method="extractive")

        basis = basis_for_grounded_answer(
            question=question,
            evidence_refs=pack.refs,
            extraction_method="extractive",
            claims=claims,
        )
        return GroundedAnswerResult(
            abstained=False,
            claims=claims,
            evidence_refs=pack.refs,
            extraction_method="extractive",
            basis=basis,
            draft_notice=DRAFT_NOTICE,
        )

    def _try_gateway(
        self,
        question: str,
        pack: EvidencePack,
        *,
        tenant_id: str,
        patient_ref: str,
    ) -> Optional[GroundedAnswerResult]:
        try:
            from src.medical.model_gateway.gateway import get_medx_model_gateway
            from src.medical.model_gateway import models as gw_models
        except ImportError:
            return None

        evidence_cites = citation_refs_for_pack(pack.refs)
        snippets = "\n".join(f"- [{item.citation_ref}] {item.snippet[:400]}" for item in pack.items[:12])
        system = (
            "You are a clinical evidence assistant. Use only the evidence snippets. "
            "Every claim must cite refs from the allowed list using PMID:, NCT:, or SetID: tokens."
        )
        user = f"Question: {question.strip()}\n\nEvidence:\n{snippets}"
        schema = {
            "type": "object",
            "properties": {
                "claims": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "text": {"type": "string"},
                            "citations": {"type": "array", "items": {"type": "string"}},
                        },
                        "required": ["text", "citations"],
                    },
                }
            },
            "required": ["claims"],
        }
        request = gw_models.GatewayRequest(
            request_id=f"grd-{uuid4().hex[:12]}",
            tenant_id=tenant_id,
            task_id="medx.grounding.answer",
            purpose="evidence_grounding",
            data_classification=gw_models.DataClassification.SYNTHETIC,
            messages=[
                gw_models.GatewayMessage(role="system", content=system),
                gw_models.GatewayMessage(role="user", content=user),
            ],
            response_schema=schema,
            evidence_refs=evidence_cites,
            execution_gate_preapproved=True,
            patient_ref=patient_ref,
            prompt_template_id=self._cfg.prompt_template_id,
            inputs_ref=hashlib.sha256(question.encode("utf-8")).hexdigest()[:16],
        )
        response = get_medx_model_gateway().invoke(request)
        if response.status != "ok" or not response.parsed:
            return None

        raw_claims = response.parsed.get("claims") if isinstance(response.parsed, dict) else None
        if not isinstance(raw_claims, list):
            return None

        allowed: Set[str] = set(evidence_cites)
        cleaned: List[GroundedClaim] = []
        for row in raw_claims:
            if not isinstance(row, dict):
                continue
            text = str(row.get("text") or "").strip()
            cites = [str(c).strip() for c in (row.get("citations") or []) if str(c).strip()]
            if not text:
                continue
            filtered_text, filtered_cites = filter_sentences_by_citations(
                f"{text} ({' '.join(cites)}).",
                allowed,
            )
            if filtered_text and filtered_cites:
                cleaned.append(GroundedClaim(text=filtered_text, citations=filtered_cites))

        if not cleaned:
            return self._abstain("insufficient_evidence_gateway_filtered", pack, extraction_method="gateway")

        basis = basis_for_grounded_answer(
            question=question,
            evidence_refs=pack.refs,
            extraction_method="gateway",
            claims=cleaned,
        )
        return GroundedAnswerResult(
            abstained=False,
            claims=cleaned,
            evidence_refs=pack.refs,
            extraction_method="gateway",
            basis=basis,
            draft_notice=DRAFT_NOTICE,
        )
