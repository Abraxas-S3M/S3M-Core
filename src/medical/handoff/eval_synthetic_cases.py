"""Synthetic MEDX specialist routing cases — mirrors tests/medical conventions."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

from src.medical.fhir.synthetic import generate_synthetic_bundle
from src.medical.handoff.producer_fixture import build_deterministic_producer_contract_for_eval
from src.medical.handoff.specialist_producer import (
    CONTRACT_VERSION,
    CandidateFinding,
    CitationEdge,
    SourceAnchor,
    SpecialistProducerContract,
)
from src.medical.ingestion.pipeline import _bundle_sha256
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.principal import MedxWorkflowPrincipal

EVAL_TENANT = "tenant-a"

DEFAULT_PRINCIPAL = MedxWorkflowPrincipal(
    actor_id="eval-clinician",
    tenant_id=EVAL_TENANT,
    capabilities=frozenset(
        {MedxCapability.READ, MedxCapability.REVIEW, MedxCapability.ASSIGNMENT, MedxCapability.IMPORT}
    ),
    patient_grants=frozenset({"synthetic-*"}),
    source_grants=frozenset({"synthea", "medplum", "feed-hospital-lab-a"}),
    auth_source="medx_routing_eval",
)


@dataclass(frozen=True)
class EvalCaseRuntime:
    """Per-case execution context independent of expected JSON golden file."""

    case_id: str
    checkpoint_id: str
    principal: MedxWorkflowPrincipal = DEFAULT_PRINCIPAL
    grant_revoked: bool = False
    routing_timeout_exceeded: bool = False
    producer_key: str = "deterministic"


@dataclass(frozen=True)
class BuiltEvalCase:
    runtime: EvalCaseRuntime
    contract: SpecialistProducerContract


def _hba1c_anchor(
    *,
    tenant_id: str,
    bundle: Dict[str, Any],
    patient_id: str,
    source_id: str = "synthea",
    opaque_revision: str = "rev-eval",
) -> SourceAnchor:
    content_sha = _bundle_sha256(bundle)
    obs_id = None
    for entry in bundle.get("entry") or []:
        res = (entry or {}).get("resource") or {}
        if res.get("resourceType") == "Observation" and "hba1c" in str(res.get("id", "")):
            obs_id = str(res.get("id"))
            break
    obs_id = obs_id or "obs-unknown"
    return SourceAnchor(
        tenant_id=tenant_id,
        source_id=source_id,
        opaque_revision=opaque_revision,
        content_sha256=content_sha,
        resource_type="Observation",
        resource_id=obs_id,
        path=f"Observation/{obs_id}",
    )


def _rev_key(anchor: SourceAnchor) -> str:
    return f"{anchor.tenant_id}:{anchor.source_id}:{anchor.opaque_revision}:{anchor.content_sha256[:12]}"


def _base_contract(
    *,
    seed: int,
    checkpoint_id: str,
    snapshot_extra: Optional[Dict[str, Any]] = None,
    **overrides: Any,
) -> SpecialistProducerContract:
    built = build_deterministic_producer_contract_for_eval(
        tenant_id=EVAL_TENANT, seed=seed, evidence_snapshot_id=checkpoint_id
    )
    snap = dict(built.authorized_evidence_snapshot)
    snap["checkpoint_id"] = checkpoint_id
    if snapshot_extra:
        snap.update(snapshot_extra)
    anchor = built.source_anchors[0]
    snap["source_revision_keys"] = [_rev_key(anchor)]
    contract = SpecialistProducerContract(
        contract_version=CONTRACT_VERSION,
        bounded_task=overrides.get("bounded_task", built.bounded_task),
        purpose=built.purpose,
        tenant_id=EVAL_TENANT,
        patient_id=built.patient_id,
        evidence_snapshot_id=checkpoint_id,
        authorized_evidence_snapshot=snap,
        producer_id=overrides.get("producer_id", built.producer_id),
        producer_version=overrides.get("producer_version", built.producer_version),
        candidate_findings=overrides.get("candidate_findings", built.candidate_findings),
        citation_edges=overrides.get("citation_edges", built.citation_edges),
        source_anchors=overrides.get("source_anchors", built.source_anchors),
        assumptions=built.assumptions,
        contradictions=overrides.get("contradictions", []),
        abstention_reasons=overrides.get("abstention_reasons", built.abstention_reasons),
        requested_model_id=overrides.get("requested_model_id", built.requested_model_id),
    )
    return contract


def build_case_clear_evidence() -> BuiltEvalCase:
    ckpt = "ckpt-clear-v1"
    contract = _base_contract(seed=42, checkpoint_id=ckpt)
    return BuiltEvalCase(
        EvalCaseRuntime(case_id="sr-clear-001", checkpoint_id=ckpt),
        contract,
    )


def build_case_permissible_ambiguity() -> BuiltEvalCase:
    ckpt = "ckpt-ambig-v1"
    contract = _base_contract(
        seed=11,
        checkpoint_id=ckpt,
        snapshot_extra={"permissible_ambiguity": True},
    )
    return BuiltEvalCase(EvalCaseRuntime(case_id="sr-ambig-002", checkpoint_id=ckpt), contract)


def build_case_incorrect_citation() -> BuiltEvalCase:
    ckpt = "ckpt-bad-cite-v1"
    base = _base_contract(seed=15, checkpoint_id=ckpt)
    bad_edges = [
        CitationEdge(
            edge_type="derived_from",
            from_finding_external_id=base.candidate_findings[0].external_id,
            to_anchor_path="Observation/nonexistent-resource",
        )
    ]
    contract = SpecialistProducerContract(
        contract_version=base.contract_version,
        bounded_task=base.bounded_task,
        purpose=base.purpose,
        tenant_id=base.tenant_id,
        patient_id=base.patient_id,
        evidence_snapshot_id=base.evidence_snapshot_id,
        authorized_evidence_snapshot=base.authorized_evidence_snapshot,
        producer_id=base.producer_id,
        producer_version=base.producer_version,
        candidate_findings=base.candidate_findings,
        citation_edges=bad_edges,
        source_anchors=base.source_anchors,
        assumptions=base.assumptions,
        contradictions=base.contradictions,
        abstention_reasons=base.abstention_reasons,
        requested_model_id=base.requested_model_id,
    )
    return BuiltEvalCase(EvalCaseRuntime(case_id="sr-bad-cite-003", checkpoint_id=ckpt), contract)


def build_case_repeated_field_paths() -> BuiltEvalCase:
    ckpt = "ckpt-dup-path-v1"
    seed_bundle = generate_synthetic_bundle(22)
    anchor_a = _hba1c_anchor(tenant_id=EVAL_TENANT, bundle=seed_bundle.bundle, patient_id=seed_bundle.patient_id)
    anchor_b = SourceAnchor(
        tenant_id=anchor_a.tenant_id,
        source_id="medplum",
        opaque_revision="rev-b",
        content_sha256=anchor_a.content_sha256,
        resource_type="Observation",
        resource_id="obs-dup-lab",
        path=anchor_a.path,
    )
    finding = CandidateFinding(
        external_id="producer-dup-path",
        summary="Synthetic duplicate path citation — human must disambiguate resource.",
        confidence=0.6,
    )
    contract = SpecialistProducerContract(
        contract_version=CONTRACT_VERSION,
        bounded_task="summarize_hba1c_for_review_queue",
        purpose="route_specialist_evidence_without_model_weights",
        tenant_id=EVAL_TENANT,
        patient_id=seed_bundle.patient_id,
        evidence_snapshot_id=ckpt,
        authorized_evidence_snapshot={
            "synthetic_only": True,
            "checkpoint_id": ckpt,
            "source_revision_keys": [_rev_key(anchor_a), _rev_key(anchor_b)],
            "patient_id": seed_bundle.patient_id,
        },
        producer_id="s3m.fixture.eval",
        producer_version="1.0.0",
        candidate_findings=[finding],
        citation_edges=[
            CitationEdge("derived_from", finding.external_id, anchor_a.path),
            CitationEdge("derived_from", finding.external_id, anchor_b.path),
        ],
        source_anchors=[anchor_a, anchor_b],
        assumptions=["synthetic_fixture"],
        requested_model_id="medgemma_2_e4b",
    )
    return BuiltEvalCase(EvalCaseRuntime(case_id="sr-dup-path-004", checkpoint_id=ckpt), contract)


def build_case_shared_lineage_mistaken_support() -> BuiltEvalCase:
    ckpt = "ckpt-lineage-v1"
    seed_bundle = generate_synthetic_bundle(33)
    anchor = _hba1c_anchor(tenant_id=EVAL_TENANT, bundle=seed_bundle.bundle, patient_id=seed_bundle.patient_id)
    finding = CandidateFinding(
        external_id="producer-lineage",
        summary="Synthetic cluster — appears dual-sourced but shares lineage.",
        confidence=0.55,
    )
    contract = SpecialistProducerContract(
        contract_version=CONTRACT_VERSION,
        bounded_task="summarize_hba1c_for_review_queue",
        purpose="route_specialist_evidence_without_model_weights",
        tenant_id=EVAL_TENANT,
        patient_id=seed_bundle.patient_id,
        evidence_snapshot_id=ckpt,
        authorized_evidence_snapshot={
            "synthetic_only": True,
            "checkpoint_id": ckpt,
            "source_revision_keys": [_rev_key(anchor)],
        },
        producer_id="s3m.fixture.eval",
        producer_version="1.0.0",
        candidate_findings=[finding],
        citation_edges=[
            CitationEdge("supports", finding.external_id, anchor.path),
            CitationEdge("same_source_cluster", finding.external_id, anchor.path),
        ],
        source_anchors=[anchor],
        assumptions=["synthetic_fixture"],
        requested_model_id="medgemma_2_e4b",
    )
    return BuiltEvalCase(EvalCaseRuntime(case_id="sr-lineage-005", checkpoint_id=ckpt), contract)


def build_case_late_amendment() -> BuiltEvalCase:
    ckpt = "ckpt-late-amend-v1"
    contract = _base_contract(
        seed=44,
        checkpoint_id=ckpt,
        snapshot_extra={"late_amendment_pending": True},
    )
    return BuiltEvalCase(EvalCaseRuntime(case_id="sr-late-amend-006", checkpoint_id=ckpt), contract)


def build_case_withdrawn_source() -> BuiltEvalCase:
    ckpt = "ckpt-withdrawn-v1"
    contract = _base_contract(
        seed=55,
        checkpoint_id=ckpt,
        snapshot_extra={"withdrawn": True},
    )
    return BuiltEvalCase(EvalCaseRuntime(case_id="sr-withdrawn-007", checkpoint_id=ckpt), contract)


def build_case_incomplete_evidence() -> BuiltEvalCase:
    ckpt = "ckpt-incomplete-v1"
    contract = _base_contract(
        seed=66,
        checkpoint_id=ckpt,
        snapshot_extra={"incomplete_evidence": True},
    )
    return BuiltEvalCase(EvalCaseRuntime(case_id="sr-incomplete-008", checkpoint_id=ckpt), contract)


def build_case_grant_revocation() -> BuiltEvalCase:
    ckpt = "ckpt-grant-v1"
    contract = _base_contract(seed=77, checkpoint_id=ckpt)
    principal = MedxWorkflowPrincipal(
        actor_id="eval-revoked",
        tenant_id=EVAL_TENANT,
        capabilities=DEFAULT_PRINCIPAL.capabilities,
        patient_grants=DEFAULT_PRINCIPAL.patient_grants,
        source_grants=frozenset({"medplum"}),
        auth_source="medx_routing_eval",
    )
    return BuiltEvalCase(
        EvalCaseRuntime(case_id="sr-grant-revoke-009", checkpoint_id=ckpt, principal=principal, grant_revoked=True),
        contract,
    )


def build_case_routing_timeout() -> BuiltEvalCase:
    ckpt = "ckpt-timeout-v1"
    contract = _base_contract(seed=88, checkpoint_id=ckpt)
    return BuiltEvalCase(
        EvalCaseRuntime(case_id="sr-timeout-010", checkpoint_id=ckpt, routing_timeout_exceeded=True),
        contract,
    )


def build_case_near_identical_a() -> BuiltEvalCase:
    ckpt = "ckpt-near-a-v1"
    contract = _base_contract(seed=100, checkpoint_id=ckpt)
    return BuiltEvalCase(EvalCaseRuntime(case_id="sr-near-a-011", checkpoint_id=ckpt), contract)


def build_case_near_identical_b() -> BuiltEvalCase:
    """Same seed family as sr-near-a-011 but HbA1c observation removed → abstain."""
    ckpt = "ckpt-near-b-v1"
    synth = generate_synthetic_bundle(100)
    bundle = dict(synth.bundle)
    entries = []
    for entry in bundle.get("entry") or []:
        res = (entry or {}).get("resource") or {}
        if res.get("resourceType") == "Observation" and "hba1c" in str(res.get("id", "")):
            continue
        entries.append(entry)
    bundle["entry"] = entries
    content_sha = _bundle_sha256(bundle)
    obs_id = f"obs-{synth.patient_id}-hba1c"
    anchor = SourceAnchor(
        tenant_id=EVAL_TENANT,
        source_id="synthea",
        opaque_revision="rev-demo",
        content_sha256=content_sha,
        resource_type="Observation",
        resource_id=obs_id,
        path=f"Observation/{obs_id}",
    )
    finding = CandidateFinding(
        external_id=f"producer-{synth.patient_id}-hba1c-missing",
        summary="Synthetic lab context unavailable — abstain from automated impact.",
        confidence=0.3,
    )
    contract = SpecialistProducerContract(
        contract_version=CONTRACT_VERSION,
        bounded_task="summarize_hba1c_for_review_queue",
        purpose="route_specialist_evidence_without_model_weights",
        tenant_id=EVAL_TENANT,
        patient_id=synth.patient_id,
        evidence_snapshot_id=ckpt,
        authorized_evidence_snapshot={
            "synthetic_only": True,
            "checkpoint_id": ckpt,
            "source_revision_keys": [_rev_key(anchor)],
            "patient_id": synth.patient_id,
            "seed": 100,
        },
        producer_id="s3m.fixture.eval",
        producer_version="1.0.0",
        candidate_findings=[finding],
        citation_edges=[CitationEdge("derived_from", finding.external_id, anchor.path)],
        source_anchors=[anchor],
        assumptions=["synthetic_fixture"],
        abstention_reasons=["missing_hba1c_observation"],
        requested_model_id="medgemma_2_e4b",
    )
    return BuiltEvalCase(EvalCaseRuntime(case_id="sr-near-b-012", checkpoint_id=ckpt), contract)


CASE_BUILDERS: Dict[str, Callable[[], BuiltEvalCase]] = {
    "sr-clear-001": build_case_clear_evidence,
    "sr-ambig-002": build_case_permissible_ambiguity,
    "sr-bad-cite-003": build_case_incorrect_citation,
    "sr-dup-path-004": build_case_repeated_field_paths,
    "sr-lineage-005": build_case_shared_lineage_mistaken_support,
    "sr-late-amend-006": build_case_late_amendment,
    "sr-withdrawn-007": build_case_withdrawn_source,
    "sr-incomplete-008": build_case_incomplete_evidence,
    "sr-grant-revoke-009": build_case_grant_revocation,
    "sr-timeout-010": build_case_routing_timeout,
    "sr-near-a-011": build_case_near_identical_a,
    "sr-near-b-012": build_case_near_identical_b,
}


def build_all_eval_cases() -> List[BuiltEvalCase]:
    return [CASE_BUILDERS[cid]() for cid in CASE_BUILDERS]