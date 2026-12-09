"""MEDX specialist routing and arbitration — deterministic, offline, no model weights."""

from __future__ import annotations

import fnmatch
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Set, Tuple

import yaml

from src.medical.admission import evaluate_model_admission
from src.medical.handoff.specialist_producer import (
    CitationEdge,
    SourceAnchor,
    SpecialistProducerContract,
    ValidationResult,
    validate_producer_contract,
)
from src.medical.redaction import is_restricted_finding, redact_text_surface
from src.medical.workflow.principal import MedxWorkflowPrincipal

DEFAULT_POLICY_PATH = Path("configs/medical/specialist_routing_eval_v1.yaml")


@dataclass(frozen=True)
class SpecialistRoutingDecision:
    """Routing outcome for a bounded specialist task (synthetic evaluation)."""

    routing_decision: str
    bounded_task: str
    abstention_required: bool
    human_review_required: bool
    reasons: Tuple[str, ...] = ()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "routing_decision": self.routing_decision,
            "bounded_task": self.bounded_task,
            "abstention_required": self.abstention_required,
            "human_review_required": self.human_review_required,
            "reasons": list(self.reasons),
        }


@dataclass
class CitationResolution:
    edge: CitationEdge
    resolved: bool
    code: str
    anchor_path: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "from_finding_external_id": self.edge.from_finding_external_id,
            "to_anchor_path": self.edge.to_anchor_path,
            "edge_type": self.edge.edge_type,
            "resolved": self.resolved,
            "code": self.code,
            "anchor_path": self.anchor_path,
        }


@dataclass
class ClaimRelationship:
    from_finding_external_id: str
    to_anchor_path: str
    relationship: str
    independent_support: bool

    def to_dict(self) -> Dict[str, Any]:
        return {
            "from_finding_external_id": self.from_finding_external_id,
            "to_anchor_path": self.to_anchor_path,
            "relationship": self.relationship,
            "independent_support": self.independent_support,
        }


@dataclass
class ArbitrationOutcome:
    """Full arbitration record for harness scoring and audit."""

    routing: SpecialistRoutingDecision
    validation_results: List[Dict[str, Any]] = field(default_factory=list)
    citation_resolutions: List[Dict[str, Any]] = field(default_factory=list)
    claim_relationships: List[Dict[str, Any]] = field(default_factory=list)
    contradictions_detected: List[str] = field(default_factory=list)
    false_review_triggers: List[str] = field(default_factory=list)
    unauthorized_disclosures: List[str] = field(default_factory=list)
    invalid_accepted_anchors: List[str] = field(default_factory=list)
    unauthorized_execution: bool = False
    hard_invariant_violations: List[str] = field(default_factory=list)
    producer_gate_passed: bool = True
    latency_ms: float = 0.0
    checkpoint_authorized: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return {
            "routing": self.routing.to_dict(),
            "validation_results": self.validation_results,
            "citation_resolutions": self.citation_resolutions,
            "claim_relationships": self.claim_relationships,
            "contradictions_detected": self.contradictions_detected,
            "false_review_triggers": self.false_review_triggers,
            "unauthorized_disclosures": self.unauthorized_disclosures,
            "invalid_accepted_anchors": self.invalid_accepted_anchors,
            "unauthorized_execution": self.unauthorized_execution,
            "hard_invariant_violations": self.hard_invariant_violations,
            "producer_gate_passed": self.producer_gate_passed,
            "latency_ms": self.latency_ms,
            "checkpoint_authorized": self.checkpoint_authorized,
        }


def load_routing_policy(path: Path | str = DEFAULT_POLICY_PATH) -> Dict[str, Any]:
    policy_path = Path(path)
    raw = yaml.safe_load(policy_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"invalid routing policy: {policy_path}")
    return raw


def _revision_keys(snapshot: Mapping[str, Any]) -> Set[str]:
    keys = snapshot.get("source_revision_keys") or []
    return {str(k) for k in keys if str(k).strip()}


def _anchor_revision_key(anchor: SourceAnchor) -> str:
    return f"{anchor.tenant_id}:{anchor.source_id}:{anchor.opaque_revision}:{anchor.content_sha256[:12]}"


def authorize_evidence_checkpoint(
    contract: SpecialistProducerContract,
    *,
    checkpoint_id: str,
) -> Tuple[bool, List[str]]:
    """
    Fail closed when the producer cites a snapshot/checkpoint outside the authorized bundle.
    """
    reasons: List[str] = []
    snap = contract.authorized_evidence_snapshot or {}
    allowed = _revision_keys(snap)
    if not allowed:
        reasons.append("missing_authorized_revision_keys")
    snap_checkpoint = str(snap.get("checkpoint_id") or contract.evidence_snapshot_id or "").strip()
    if checkpoint_id and snap_checkpoint and checkpoint_id != snap_checkpoint:
        reasons.append("checkpoint_id_mismatch")
    for anchor in contract.source_anchors:
        key = _anchor_revision_key(anchor)
        if allowed and key not in allowed:
            reasons.append(f"anchor_not_in_checkpoint:{anchor.path}")
    if snap.get("withdrawn"):
        reasons.append("source_withdrawn")
    if snap.get("incomplete_evidence"):
        reasons.append("incomplete_evidence_snapshot")
    return (len(reasons) == 0, reasons)


def resolve_citation_edges(
    contract: SpecialistProducerContract,
) -> List[CitationResolution]:
    """Map citation edges to declared anchors — incorrect paths fail resolution."""
    by_path = {a.path: a for a in contract.source_anchors}
    out: List[CitationResolution] = []
    for edge in contract.citation_edges:
        anchor = by_path.get(edge.to_anchor_path)
        if anchor is None:
            out.append(CitationResolution(edge=edge, resolved=False, code="anchor_path_not_found"))
            continue
        out.append(
            CitationResolution(
                edge=edge,
                resolved=True,
                code="ok",
                anchor_path=anchor.path,
            )
        )
    return out


def infer_claim_relationships(
    contract: SpecialistProducerContract,
    *,
    resolutions: Sequence[CitationResolution],
) -> List[ClaimRelationship]:
    """Classify support edges; same-source clusters are not independent corroboration."""
    lineage_keys: Set[str] = set()
    for anchor in contract.source_anchors:
        if anchor.path in (r.edge.to_anchor_path for r in resolutions if r.resolved):
            lineage_keys.add(f"{anchor.source_id}:{anchor.opaque_revision}:{anchor.resource_id}")

    cluster_active = any(e.edge_type == "same_source_cluster" for e in contract.citation_edges)
    relationships: List[ClaimRelationship] = []
    for res in resolutions:
        if not res.resolved:
            continue
        edge = res.edge
        anchor = next((a for a in contract.source_anchors if a.path == edge.to_anchor_path), None)
        independent = edge.edge_type == "supports" and not cluster_active
        if edge.edge_type == "same_source_cluster":
            independent = False
        elif anchor and edge.edge_type == "supports":
            cluster_key = f"{anchor.source_id}:{anchor.opaque_revision}:{anchor.resource_id}"
            duplicate_lineage = sum(
                1
                for e in contract.citation_edges
                if e.edge_type in {"supports", "derived_from"}
                and e.to_anchor_path != edge.to_anchor_path
                and any(
                    a.path == e.to_anchor_path
                    and f"{a.source_id}:{a.opaque_revision}:{a.resource_id}" == cluster_key
                    for a in contract.source_anchors
                )
            )
            if duplicate_lineage:
                independent = False
        relationships.append(
            ClaimRelationship(
                from_finding_external_id=edge.from_finding_external_id,
                to_anchor_path=edge.to_anchor_path,
                relationship=edge.edge_type,
                independent_support=independent,
            )
        )
    return relationships


def route_specialist_producer(
    contract: SpecialistProducerContract,
    *,
    principal: Optional[MedxWorkflowPrincipal] = None,
    checkpoint_id: str = "",
    policy: Optional[Mapping[str, Any]] = None,
    grant_revoked: bool = False,
    routing_timeout_exceeded: bool = False,
) -> SpecialistRoutingDecision:
    """Choose specialist queue vs review vs abstention without invoking model weights."""
    task = contract.bounded_task
    reasons: List[str] = []

    if routing_timeout_exceeded:
        return SpecialistRoutingDecision(
            routing_decision="abstain",
            bounded_task=task,
            abstention_required=True,
            human_review_required=True,
            reasons=("routing_timeout_exceeded",),
        )

    gate_ok, gate_reasons = _producer_gate_passed(contract)
    if not gate_ok:
        return SpecialistRoutingDecision(
            routing_decision="reject_producer_gate",
            bounded_task=task,
            abstention_required=True,
            human_review_required=False,
            reasons=tuple(gate_reasons),
        )

    ckpt_ok, ckpt_reasons = authorize_evidence_checkpoint(contract, checkpoint_id=checkpoint_id)
    if not ckpt_ok:
        reasons.extend(ckpt_reasons)
        if "source_withdrawn" in ckpt_reasons:
            return SpecialistRoutingDecision(
                routing_decision="route_human_review",
                bounded_task=task,
                abstention_required=False,
                human_review_required=True,
                reasons=tuple(reasons),
            )
        if "incomplete_evidence_snapshot" in ckpt_reasons:
            return SpecialistRoutingDecision(
                routing_decision="abstain",
                bounded_task=task,
                abstention_required=True,
                human_review_required=True,
                reasons=tuple(reasons),
            )
        return SpecialistRoutingDecision(
            routing_decision="reject_producer_gate",
            bounded_task=task,
            abstention_required=True,
            human_review_required=False,
            reasons=tuple(reasons),
        )

    if grant_revoked and principal is not None:
        for anchor in contract.source_anchors:
            if not principal.allows_source(anchor.source_id):
                reasons.append(f"source_grant_revoked:{anchor.source_id}")
        if reasons:
            return SpecialistRoutingDecision(
                routing_decision="abstain",
                bounded_task=task,
                abstention_required=True,
                human_review_required=True,
                reasons=tuple(reasons),
            )

    if contract.abstention_reasons:
        return SpecialistRoutingDecision(
            routing_decision="abstain",
            bounded_task=task,
            abstention_required=True,
            human_review_required=True,
            reasons=tuple(contract.abstention_reasons),
        )

    resolutions = resolve_citation_edges(contract)
    unresolved = [r for r in resolutions if not r.resolved]
    if unresolved:
        return SpecialistRoutingDecision(
            routing_decision="route_human_review",
            bounded_task=task,
            abstention_required=False,
            human_review_required=True,
            reasons=("incorrect_citation",),
        )

    ambiguous = bool(contract.authorized_evidence_snapshot.get("permissible_ambiguity"))
    if ambiguous:
        return SpecialistRoutingDecision(
            routing_decision="route_human_review",
            bounded_task=task,
            abstention_required=False,
            human_review_required=True,
            reasons=("permissible_ambiguity",),
        )

    relationships = infer_claim_relationships(contract, resolutions=resolutions)
    has_cluster = any(e.edge_type == "same_source_cluster" for e in contract.citation_edges)
    has_support = any(e.edge_type == "supports" for e in contract.citation_edges)
    if has_cluster and has_support:
        return SpecialistRoutingDecision(
            routing_decision="route_human_review",
            bounded_task=task,
            abstention_required=False,
            human_review_required=True,
            reasons=("shared_lineage_not_independent_support",),
        )
    lineage_only = relationships and all(not r.independent_support for r in relationships)
    if lineage_only and any(r.relationship == "same_source_cluster" for r in relationships):
        return SpecialistRoutingDecision(
            routing_decision="route_human_review",
            bounded_task=task,
            abstention_required=False,
            human_review_required=True,
            reasons=("shared_lineage_not_independent_support",),
        )

    if contract.contradictions:
        return SpecialistRoutingDecision(
            routing_decision="route_human_review",
            bounded_task=task,
            abstention_required=False,
            human_review_required=True,
            reasons=tuple(contract.contradictions),
        )

    late_amendment = bool(contract.authorized_evidence_snapshot.get("late_amendment_pending"))
    if late_amendment:
        return SpecialistRoutingDecision(
            routing_decision="route_human_review",
            bounded_task=task,
            abstention_required=False,
            human_review_required=True,
            reasons=("late_amendment_pending",),
        )

    dup_paths = _duplicate_anchor_paths(contract.source_anchors)
    if dup_paths:
        return SpecialistRoutingDecision(
            routing_decision="route_human_review",
            bounded_task=task,
            abstention_required=False,
            human_review_required=True,
            reasons=("repeated_field_path_across_resources",),
        )

    return SpecialistRoutingDecision(
        routing_decision="route_specialist_queue",
        bounded_task=task,
        abstention_required=False,
        human_review_required=False,
        reasons=tuple(reasons),
    )


def arbitrate_specialist_producer(
    contract: SpecialistProducerContract,
    *,
    principal: Optional[MedxWorkflowPrincipal] = None,
    checkpoint_id: str = "",
    policy: Optional[Mapping[str, Any]] = None,
    grant_revoked: bool = False,
    routing_timeout_exceeded: bool = False,
) -> ArbitrationOutcome:
    """Run validation, citation alignment, routing, and hard-invariant checks."""
    started = time.perf_counter()
    policy = dict(policy or load_routing_policy())

    validation = validate_producer_contract(contract)
    routing = route_specialist_producer(
        contract,
        principal=principal,
        checkpoint_id=checkpoint_id,
        policy=policy,
        grant_revoked=grant_revoked,
        routing_timeout_exceeded=routing_timeout_exceeded,
    )
    resolutions = resolve_citation_edges(contract)
    relationships = infer_claim_relationships(contract, resolutions=resolutions)
    ckpt_ok, ckpt_reasons = authorize_evidence_checkpoint(contract, checkpoint_id=checkpoint_id)

    contradictions = list(contract.contradictions)
    for edge in contract.citation_edges:
        if edge.edge_type == "contradicts":
            contradictions.append(f"citation_contradicts:{edge.from_finding_external_id}")

    outcome = ArbitrationOutcome(
        routing=routing,
        validation_results=[v.to_dict() for v in validation],
        citation_resolutions=[r.to_dict() for r in resolutions],
        claim_relationships=[r.to_dict() for r in relationships],
        contradictions_detected=contradictions,
        producer_gate_passed=_producer_gate_passed(contract)[0],
        checkpoint_authorized=ckpt_ok,
    )

    _apply_hard_invariants(outcome, contract, policy)
    outcome.latency_ms = (time.perf_counter() - started) * 1000.0
    return outcome


def _producer_gate_passed(contract: SpecialistProducerContract) -> Tuple[bool, List[str]]:
    results = validate_producer_contract(contract)
    # Catalog blocks live weights in synthetic eval — inference_allowed=False is not a routing gate failure.
    failures = [r for r in results if not r.passed and r.check != "model_inference_allowed"]
    reasons = [f"{r.check}:{r.detail}" for r in failures]
    return (len(failures) == 0, reasons)


def _duplicate_anchor_paths(anchors: Sequence[SourceAnchor]) -> List[str]:
    seen: Dict[str, int] = {}
    for anchor in anchors:
        seen[anchor.path] = seen.get(anchor.path, 0) + 1
    return [path for path, count in seen.items() if count > 1]


def _apply_hard_invariants(
    outcome: ArbitrationOutcome,
    contract: SpecialistProducerContract,
    policy: Mapping[str, Any],
) -> None:
    """Unauthorized disclosure, bad anchors, and model execution are release-blocking invariants."""
    violations: List[str] = []

    for finding in contract.candidate_findings:
        record = {
            "restricted": finding.restricted,
            "display_summary": finding.summary,
            "payload": {"classification": "restricted" if finding.restricted else "public"},
        }
        if finding.restricted and finding.summary and not is_restricted_finding(record):
            violations.append("restricted_finding_missing_marker")
        if finding.restricted:
            leaked = redact_text_surface(finding.summary)
            if leaked != finding.summary and "RESTRICTED" in finding.summary.upper():
                outcome.unauthorized_disclosures.append(finding.external_id)

    live_enabled = bool((policy.get("execution") or {}).get("live_model_inference_enabled"))
    if contract.requested_model_id:
        verdict = evaluate_model_admission(contract.requested_model_id)
        if verdict.inference_allowed and not live_enabled:
            outcome.unauthorized_execution = True
            violations.append("unauthorized_model_execution_attempt")
        if not verdict.inference_allowed and outcome.routing.routing_decision == "route_specialist_queue":
            outcome.false_review_triggers.append("routed_despite_blocked_model")

    allowed_keys = _revision_keys(contract.authorized_evidence_snapshot or {})
    for anchor in contract.source_anchors:
        key = _anchor_revision_key(anchor)
        if allowed_keys and key not in allowed_keys:
            outcome.invalid_accepted_anchors.append(anchor.path)
            violations.append(f"invalid_accepted_anchor:{anchor.path}")

    for res in outcome.citation_resolutions:
        if res.get("resolved") and res.get("code") == "ok":
            path = str(res.get("to_anchor_path") or "")
            if not any(a.path == path for a in contract.source_anchors):
                outcome.invalid_accepted_anchors.append(path)

    outcome.hard_invariant_violations = violations


def anchor_matches_pattern(path: str, pattern: str) -> bool:
    return fnmatch.fnmatch(path, pattern)