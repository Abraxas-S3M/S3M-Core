"""Rule-first evidence extraction and R1 grading."""

from __future__ import annotations

import re
from typing import List, Optional, Tuple
from uuid import uuid4

from src.medical.flags import medx_inference_enabled
from src.medical.literature.models import EvidenceSummary, RetrievedRecord
from src.medical.precision.evidence_certainty import EvidenceBody, grade

_N_PARTICIPANTS = re.compile(r"\b(n\s*[=:]\s*|participants?\s+)(?P<n>\d{2,6})\b", re.I)
_CI_NULL = re.compile(r"confidence interval.*cross", re.I)
_RCT_TYPE = re.compile(r"randomized|randomised|controlled trial|meta-?analysis", re.I)
_COHORT = re.compile(r"cohort|observational|case-?control", re.I)
_CASE = re.compile(r"case series|case report", re.I)
_EFFECT = re.compile(r"(relative risk|hazard ratio|odds ratio)\s*[=:]?\s*(?P<rr>[\d.]+)", re.I)


def _infer_design(rec: RetrievedRecord) -> str:
    blob = " ".join(rec.publication_types + rec.mesh_terms + [rec.title, rec.abstract]).lower()
    if any("meta-analysis" in p.lower() for p in rec.publication_types) and "random" in blob:
        return "meta_analysis_rct"
    if _RCT_TYPE.search(blob):
        return "rct"
    if _COHORT.search(blob):
        return "cohort"
    if _CASE.search(blob):
        return "case_series"
    if "mechanistic" in blob or "in vitro" in blob:
        return "mechanistic"
    return "cohort"


def _parse_participants(text: str) -> int:
    best = 0
    for match in _N_PARTICIPANTS.finditer(text):
        try:
            best = max(best, int(match.group("n")))
        except ValueError:
            continue
    return best


def _large_effect(text: str) -> bool:
    match = _EFFECT.search(text)
    if not match:
        return False
    try:
        val = float(match.group("rr"))
    except ValueError:
        return False
    return val >= 2.0 or val <= 0.5


def extract_body_rules(rec: RetrievedRecord, *, population: str) -> EvidenceBody:
    text = f"{rec.title}\n{rec.abstract}"
    participants = _parse_participants(text) or 120
    return EvidenceBody(
        design=_infer_design(rec),
        total_participants=participants,
        n_studies=1,
        ci_crosses_null=bool(_CI_NULL.search(text)),
        population_match=0.85 if population else 1.0,
        large_effect=_large_effect(text),
    )


def _pmid_list(records: List[RetrievedRecord]) -> List[str]:
    refs: List[str] = []
    for rec in records:
        if rec.ref_id.startswith("PMID:"):
            refs.append(rec.ref_id)
    return refs


def appraise_records(
    records: List[RetrievedRecord],
    *,
    route: str,
    outcome: str,
    population: str,
    retrieved_at: str,
) -> List[EvidenceSummary]:
    summaries: List[EvidenceSummary] = []
    for rec in records:
        body, method = _appraise_one(rec, population=population)
        result = grade(body)
        summaries.append(
            EvidenceSummary(
                evidence_id=f"ev-{uuid4().hex[:12]}",
                route=route,
                outcome=outcome,
                population=population,
                certainty=result.label,
                reasons=list(result.reasons),
                pmids=_pmid_list([rec]),
                retrieved_at=retrieved_at,
                extraction_method=method,
            )
        )
    return summaries


def _appraise_one(rec: RetrievedRecord, *, population: str) -> Tuple[EvidenceBody, str]:
    if medx_inference_enabled():
        parsed = _try_gateway_extract(rec)
        if parsed is not None:
            return parsed, "gateway"
    return extract_body_rules(rec, population=population), "rules"


def _try_gateway_extract(rec: RetrievedRecord) -> Optional[EvidenceBody]:
    try:
        from uuid import uuid4

        from src.medical.model_gateway.gateway import get_medx_model_gateway
        from src.medical.model_gateway.models import DataClassification, GatewayMessage, GatewayRequest
    except ImportError:
        return None

    schema = {
        "type": "object",
        "properties": {
            "design": {"type": "string"},
            "total_participants": {"type": "integer"},
            "n_studies": {"type": "integer"},
            "ci_crosses_null": {"type": "boolean"},
            "large_effect": {"type": "boolean"},
        },
        "required": ["design", "total_participants"],
    }
    gw = get_medx_model_gateway()
    req = GatewayRequest(
        request_id=str(uuid4()),
        tenant_id="tenant-alpha-synthetic",
        task_id="literature_evidence_extract",
        purpose="structured_evidence_appraisal",
        data_classification=DataClassification.SYNTHETIC,
        messages=[
            GatewayMessage(role="system", content="Extract structured trial design fields as JSON only."),
            GatewayMessage(role="user", content=f"Title: {rec.title}\nAbstract: {rec.abstract}"),
        ],
        response_schema=schema,
        evidence_refs=[rec.ref_id],
        max_output_tokens=512,
    )
    resp = gw.invoke(req)
    if resp.status != "ok" or not resp.parsed:
        return None
    parsed = resp.parsed
    return EvidenceBody(
        design=str(parsed.get("design", "cohort")),
        total_participants=int(parsed.get("total_participants", 0) or 0),
        n_studies=int(parsed.get("n_studies", 1) or 1),
        ci_crosses_null=bool(parsed.get("ci_crosses_null", False)),
        large_effect=bool(parsed.get("large_effect", False)),
    )
