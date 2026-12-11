"""FHIR QuestionnaireResponse-style PRO capture and positive-risk routing (MX-09)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Tuple
from uuid import uuid4

from src.medical.patient_inputs.constants import INSTRUMENT_LICENCE
from src.medical.patient_inputs.models import CareTeamRiskTask, ProSubmissionRequest

# Synthetic scoring — positive items route to care team; no automated clinical advice.
_PHQ9_POSITIVE = {"phq9-q9"}  # self-harm item
_GAD7_POSITIVE_THRESHOLD = 3  # item score >= 3 flags review


def _answers_map(req: ProSubmissionRequest) -> Dict[str, Any]:
    return {a.link_id: a.value for a in req.answers}


def score_phq9(answers: Dict[str, Any]) -> Tuple[int, List[str]]:
    total = 0
    positive: List[str] = []
    for link_id, value in answers.items():
        try:
            score = int(value)
        except (TypeError, ValueError):
            continue
        total += max(0, min(score, 3))
        if link_id in _PHQ9_POSITIVE and score > 0:
            positive.append(link_id)
        elif score >= 2 and link_id.startswith("phq9-"):
            positive.append(link_id)
    return total, positive


def score_gad7(answers: Dict[str, Any]) -> Tuple[int, List[str]]:
    total = 0
    positive: List[str] = []
    for link_id, value in answers.items():
        try:
            score = int(value)
        except (TypeError, ValueError):
            continue
        total += max(0, min(score, 3))
        if score >= _GAD7_POSITIVE_THRESHOLD:
            positive.append(link_id)
    return total, positive


def build_fhir_questionnaire_response(req: ProSubmissionRequest, *, total_score: int) -> Dict[str, Any]:
    licence = INSTRUMENT_LICENCE.get(req.instrument_key, {})
    return {
        "resourceType": "QuestionnaireResponse",
        "id": f"qr-{uuid4().hex[:10]}",
        "questionnaire": f"urn:medx:instrument:{req.instrument_key}:{req.questionnaire_version}",
        "status": "completed",
        "authored": req.provenance.measured_at.isoformat(),
        "item": [
            {"linkId": a.link_id, "answer": [{"valueInteger": a.value}]} for a in req.answers
        ],
        "extension": [
            {
                "url": "urn:medx:instrument-licence",
                "valueString": str(licence.get("licence_status") or "unknown"),
            },
            {"url": "urn:medx:instrument-total-score", "valueInteger": total_score},
        ],
        "draft_notice": "DRAFT — clinician review required",
    }


def build_pro_entry(req: ProSubmissionRequest) -> Tuple[Dict[str, Any], List[CareTeamRiskTask]]:
    answers = _answers_map(req)
    positive: List[str] = []
    total = 0
    if req.instrument_key == "phq9":
        total, positive = score_phq9(answers)
    elif req.instrument_key == "gad7":
        total, positive = score_gad7(answers)
    else:
        total = 0
        for value in answers.values():
            try:
                total += int(value)
            except (TypeError, ValueError):
                pass

    qr = build_fhir_questionnaire_response(req, total_score=total)
    entry_id = f"pro-{uuid4().hex[:12]}"
    body: Dict[str, Any] = {
        "entry_id": entry_id,
        "instrument_key": req.instrument_key,
        "instrument_licence": INSTRUMENT_LICENCE.get(req.instrument_key),
        "total_score": total,
        "positive_risk_items": positive,
        "questionnaire_response": qr,
        "draft_notice": "DRAFT — clinician review required",
    }

    tasks: List[CareTeamRiskTask] = []
    if positive:
        now = datetime.now(timezone.utc).isoformat()
        tasks.append(
            CareTeamRiskTask(
                task_id=f"risk-{uuid4().hex[:12]}",
                patient_id=req.patient_id,
                instrument_key=req.instrument_key,
                reason="positive_pro_screen_item",
                positive_items=positive,
                created_at=now,
            )
        )
    return body, tasks
