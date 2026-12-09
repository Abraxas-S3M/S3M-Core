"""Next S3M specialist producer contract — bounded purpose, anchors, and validation results."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Literal, Optional

from src.medical.admission import evaluate_model_admission
from src.medical.clinical_safety import evaluate_clinical_output
from src.medical.registry import MedxModelRegistry

CONTRACT_VERSION = "s3m.medx.specialist_producer.v1"
CONTRACT_VERSION_V1 = CONTRACT_VERSION
CONTRACT_VERSION_V2 = "s3m.medx.specialist_producer.v2"

CitationEdgeType = Literal["supports", "contradicts", "derived_from", "same_source_cluster"]
ProducerKind = Literal["fixture", "model"]


@dataclass
class SourceAnchor:
    tenant_id: str
    source_id: str
    opaque_revision: str
    content_sha256: str
    resource_type: str
    resource_id: str
    path: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "tenant_id": self.tenant_id,
            "source_id": self.source_id,
            "opaque_revision": self.opaque_revision,
            "content_sha256": self.content_sha256,
            "resource_type": self.resource_type,
            "resource_id": self.resource_id,
            "path": self.path,
        }


@dataclass
class CitationEdge:
    edge_type: CitationEdgeType
    from_finding_external_id: str
    to_anchor_path: str = ""
    to_anchor_id: str = ""

    def to_dict(self) -> Dict[str, Any]:
        payload = {
            "edge_type": self.edge_type,
            "from_finding_external_id": self.from_finding_external_id,
        }
        if self.to_anchor_id:
            payload["to_anchor_id"] = self.to_anchor_id
        if self.to_anchor_path:
            payload["to_anchor_path"] = self.to_anchor_path
        return payload


@dataclass
class CandidateFinding:
    external_id: str
    summary: str
    confidence: float
    restricted: bool = False
    claim_type: str = ""

    def to_dict(self) -> Dict[str, Any]:
        payload = {
            "external_id": self.external_id,
            "summary": self.summary,
            "confidence": self.confidence,
            "restricted": self.restricted,
        }
        if self.claim_type:
            payload["claim_type"] = self.claim_type
        return payload


@dataclass
class ValidationResult:
    check: str
    passed: bool
    detail: str

    def to_dict(self) -> Dict[str, Any]:
        return {"check": self.check, "passed": self.passed, "detail": self.detail}


@dataclass
class SpecialistProducerContract:
    contract_version: str
    bounded_task: str
    purpose: str
    tenant_id: str
    patient_id: str
    evidence_snapshot_id: str
    authorized_evidence_snapshot: Dict[str, Any]
    producer_id: str
    producer_version: str
    candidate_findings: List[CandidateFinding] = field(default_factory=list)
    citation_edges: List[CitationEdge] = field(default_factory=list)
    source_anchors: List[SourceAnchor] = field(default_factory=list)
    assumptions: List[str] = field(default_factory=list)
    contradictions: List[str] = field(default_factory=list)
    abstention_reasons: List[str] = field(default_factory=list)
    validation_results: List[ValidationResult] = field(default_factory=list)
    requested_model_id: Optional[str] = None
    producer_kind: Optional[str] = None
    model_run_provenance: Optional[Dict[str, Any]] = None

    def to_dict(self) -> Dict[str, Any]:
        payload = {
            "contract_version": self.contract_version,
            "bounded_task": self.bounded_task,
            "purpose": self.purpose,
            "tenant_id": self.tenant_id,
            "patient_id": self.patient_id,
            "evidence_snapshot_id": self.evidence_snapshot_id,
            "authorized_evidence_snapshot": self.authorized_evidence_snapshot,
            "producer_id": self.producer_id,
            "producer_version": self.producer_version,
            "candidate_findings": [f.to_dict() for f in self.candidate_findings],
            "citation_edges": [e.to_dict() for e in self.citation_edges],
            "source_anchors": [a.to_dict() for a in self.source_anchors],
            "assumptions": list(self.assumptions),
            "contradictions": list(self.contradictions),
            "abstention_reasons": list(self.abstention_reasons),
            "validation_results": [v.to_dict() for v in self.validation_results],
            "requested_model_id": self.requested_model_id,
        }
        if self.producer_kind:
            payload["producer_kind"] = self.producer_kind
        if self.model_run_provenance:
            payload["model_run_provenance"] = dict(self.model_run_provenance)
        return payload


def validate_producer_contract(
    contract: SpecialistProducerContract,
    *,
    registry: Optional[MedxModelRegistry] = None,
) -> List[ValidationResult]:
    """Run deterministic validation — manifest registration alone never grants inference."""
    results: List[ValidationResult] = []

    if contract.contract_version not in (CONTRACT_VERSION_V1, CONTRACT_VERSION_V2):
        results.append(
            ValidationResult(
                "contract_version",
                False,
                f"expected {CONTRACT_VERSION_V1} or {CONTRACT_VERSION_V2}",
            )
        )
    else:
        results.append(ValidationResult("contract_version", True, "ok"))

    if not contract.bounded_task.strip() or len(contract.bounded_task) > 256:
        results.append(ValidationResult("bounded_task", False, "task bounds invalid"))
    else:
        results.append(ValidationResult("bounded_task", True, "ok"))

    if not contract.authorized_evidence_snapshot.get("source_revision_keys"):
        results.append(ValidationResult("evidence_snapshot", False, "missing revision keys"))
    else:
        results.append(ValidationResult("evidence_snapshot", True, "ok"))

    for finding in contract.candidate_findings:
        safety = evaluate_clinical_output(finding.summary)
        results.append(
            ValidationResult(
                f"clinical_safety:{finding.external_id}",
                safety.allowed,
                ";".join(safety.violations) or "ok",
            )
        )

    if contract.requested_model_id:
        verdict = evaluate_model_admission(contract.requested_model_id, registry)
        results.append(
            ValidationResult(
                "model_admitted",
                verdict.admitted,
                ";".join(verdict.reasons) or "ok",
            )
        )
        results.append(
            ValidationResult(
                "model_inference_allowed",
                verdict.inference_allowed,
                "manifest_and_catalog_gate",
            )
        )
    else:
        results.append(ValidationResult("model_inference_allowed", True, "no_model_requested"))

    contract.validation_results = results
    return results