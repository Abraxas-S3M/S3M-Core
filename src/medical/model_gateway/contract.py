"""Convert gateway responses into specialist producer contracts."""

from __future__ import annotations

import uuid
from typing import Any, Dict, Optional

from src.medical.handoff.specialist_producer import (
    CONTRACT_VERSION,
    CandidateFinding,
    SpecialistProducerContract,
)
from src.medical.model_gateway.models import DataClassification, GatewayMessage, GatewayRequest, GatewayResponse
from src.medical.task_router.registry import ProducerRegistration
from src.medical.task_router.snapshots import TrustedEvidenceSnapshot


def classify_snapshot_data(snapshot: TrustedEvidenceSnapshot) -> DataClassification:
    meta = snapshot.payload.get("data_classification") or snapshot.payload.get("classification")
    if isinstance(meta, str) and meta.strip():
        normalized = meta.strip().upper()
        for dc in DataClassification:
            if dc.value == normalized:
                return dc
    if snapshot.payload.get("synthetic_only") is True:
        return DataClassification.SYNTHETIC
    if snapshot.to_authorized_dict().get("synthetic_only"):
        return DataClassification.SYNTHETIC
    return DataClassification.DEIDENTIFIED


def build_gateway_request(
    *,
    producer: ProducerRegistration,
    snapshot: TrustedEvidenceSnapshot,
    purpose: str,
    task_id: str,
    task_params: Optional[Dict[str, Any]] = None,
    deadline_ms: int = 30_000,
) -> GatewayRequest:
    payload = dict(snapshot.payload or {})
    user_lines = [
        f"task_id={task_id}",
        f"purpose={purpose}",
        f"patient_id={snapshot.patient_id}",
    ]
    if task_params:
        user_lines.append(f"task_params={task_params}")
    for key in ("amended_impression", "clinical_summary", "prompt", "text"):
        if payload.get(key):
            user_lines.append(str(payload[key]))
    if not any(payload.get(k) for k in ("amended_impression", "clinical_summary", "prompt", "text")):
        user_lines.append(f"snapshot_modalities={sorted(snapshot.modalities)}")

    system = (
        "You are a MEDX specialist assistant. Provide concise clinical-language summary "
        "for human review only. Do not issue treatment or medication orders."
    )
    return GatewayRequest(
        request_id=str(uuid.uuid4()),
        tenant_id=snapshot.tenant_id,
        task_id=task_id,
        purpose=purpose,
        data_classification=classify_snapshot_data(snapshot),
        messages=[
            GatewayMessage(role="system", content=system),
            GatewayMessage(role="user", content="\n".join(user_lines)),
        ],
        preferred_engine_id=str(producer.model_id or ""),
        execution_gate_preapproved=True,
        deadline_ms=deadline_ms,
        evidence_refs=list(snapshot.source_revision_keys),
    )


def gateway_response_to_contract(
    response: GatewayResponse,
    *,
    producer: ProducerRegistration,
    snapshot: TrustedEvidenceSnapshot,
    purpose: str,
    task_id: str,
) -> SpecialistProducerContract:
    finding_id = f"model-{uuid.uuid4()}"
    summary = str(response.content or "").strip()
    if not summary:
        summary = "Model returned empty text; clinician review required."
    return SpecialistProducerContract(
        contract_version=CONTRACT_VERSION,
        bounded_task=task_id,
        purpose=purpose,
        tenant_id=snapshot.tenant_id,
        patient_id=snapshot.patient_id,
        evidence_snapshot_id=snapshot.snapshot_id,
        authorized_evidence_snapshot=snapshot.to_authorized_dict(),
        producer_id=producer.producer_id,
        producer_version=producer.producer_version,
        candidate_findings=[
            CandidateFinding(
                external_id=finding_id,
                summary=summary,
                confidence=0.55,
                claim_type="model_assist",
            )
        ],
        assumptions=["model_gateway_output_requires_human_review"],
        producer_kind="model",
        requested_model_id=producer.model_id,
        model_run_provenance={
            "gateway_status": response.status,
            "provider_id": response.provider_id,
            "model_id": response.model_id,
            "usage": response.usage.model_dump(),
            "latency_ms": response.latency_ms,
            "cost_usd": str(response.cost_usd),
            "block_reason": response.block_reason,
        },
    )


def deterministic_fallback_audit(
    *,
    reason: str,
    model_id: Optional[str],
    gateway: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    payload: Dict[str, Any] = {
        "model_execution_fallback": True,
        "reason": reason,
        "model_id": model_id,
    }
    if gateway:
        payload["gateway"] = gateway
    return payload


def is_blocked_or_abstained(response: GatewayResponse) -> bool:
    return response.status in {"blocked", "abstained", "error", "timeout"}