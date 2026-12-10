"""Server-side producer boundary validation — snapshots and citations are authoritative."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from src.medical.admission import evaluate_model_admission
from src.medical.clinical_safety import evaluate_clinical_output
from src.medical.handoff.evidence_snapshot import PRODUCER_POLICY_VERSION, allowed_claim_types_for_task
from src.medical.handoff.specialist_producer import (
    CONTRACT_VERSION_V1,
    CONTRACT_VERSION_V2,
    SpecialistProducerContract,
    ValidationResult,
)
from src.medical.persistence.store import MedxPersistenceStore, revision_key
from src.medical.workflow.citation import match_anchors_for_path, resolve_field_anchor
from src.medical.workflow.principal import MedxWorkflowPrincipal

_MAX_REJECTION_REASONS = 32
_MAX_REASON_LEN = 256

_SUPPORTING_EDGE_TYPES = frozenset({"supports", "derived_from"})


@dataclass
class ProducerDisposition:
    """Recomputed server disposition — producer-supplied validation flags are ignored."""

    accept: bool
    materialize_candidates: bool
    lifecycle_state: str = "draft_review"
    reasons: List[str] = field(default_factory=list)
    validation_results: List[ValidationResult] = field(default_factory=list)

    def bounded_reasons(self) -> List[str]:
        out: List[str] = []
        for reason in self.reasons[:_MAX_REJECTION_REASONS]:
            out.append(reason[:_MAX_REASON_LEN])
        return out


def _reject(disposition: ProducerDisposition, code: str, detail: str) -> ProducerDisposition:
    disposition.accept = False
    disposition.materialize_candidates = False
    disposition.reasons.append(f"{code}:{detail}")
    disposition.validation_results.append(ValidationResult(code, False, detail))
    return disposition


def producer_submission_dedupe_key(contract: SpecialistProducerContract) -> str:
    external_ids = sorted(f.external_id for f in contract.candidate_findings)
    material = json.dumps(
        {
            "snapshot": contract.evidence_snapshot_id,
            "producer": contract.producer_id,
            "findings": external_ids,
        },
        sort_keys=True,
    )
    return hashlib.sha256(material.encode()).hexdigest()[:32]


def _snapshot_stale(
    store: MedxPersistenceStore, *, tenant_id: str, snapshot: dict[str, Any]
) -> Optional[str]:
    if snapshot.get("invalidated_at"):
        return "snapshot_invalidated"
    delivery = store.get_accepted_delivery_by_revision_key(
        tenant_id=tenant_id, source_revision_key=str(snapshot["committed_revision_key"])
    )
    if delivery is None:
        return "committed_revision_missing"
    head = store.connection().execute(
        """
        SELECT opaque_revision, content_sha256 FROM source_heads
        WHERE tenant_id = ? AND source_id = ?;
        """,
        (tenant_id, str(delivery["source_id"])),
    ).fetchone()
    if head is None:
        return "source_head_missing"
    current_key = revision_key(
        tenant_id=tenant_id,
        source_id=str(delivery["source_id"]),
        opaque_revision=str(head["opaque_revision"]),
        content_sha256=str(head["content_sha256"]),
    )
    if current_key != str(snapshot["committed_revision_key"]):
        return "snapshot_stale_vs_source_head"
    return None


def validate_producer_submission(
    store: MedxPersistenceStore,
    *,
    principal: MedxWorkflowPrincipal,
    contract: SpecialistProducerContract,
) -> ProducerDisposition:
    disposition = ProducerDisposition(accept=True, materialize_candidates=True)
    disposition.validation_results.append(
        ValidationResult("policy_version", True, PRODUCER_POLICY_VERSION)
    )

    version = contract.contract_version
    if version not in (CONTRACT_VERSION_V1, CONTRACT_VERSION_V2):
        return _reject(disposition, "contract_version", f"unsupported {version!r}")

    if version == CONTRACT_VERSION_V1:
        return _reject(
            disposition,
            "contract_version",
            "v1 submissions cannot materialize without server snapshot v2",
        )

    if contract.tenant_id != principal.tenant_id:
        return _reject(disposition, "tenant_mismatch", "submission tenant does not match principal")
    if not principal.allows_patient(contract.patient_id):
        return _reject(disposition, "patient_unauthorized", "patient outside grants")

    snapshot = store.get_producer_evidence_snapshot(
        tenant_id=principal.tenant_id, snapshot_id=contract.evidence_snapshot_id
    )
    if snapshot is None:
        return _reject(disposition, "snapshot_missing", "evidence_snapshot_id not issued by server")

    if snapshot["bounded_task"] != contract.bounded_task:
        return _reject(disposition, "task_mismatch", "bounded_task does not match snapshot")
    if snapshot["patient_id"] != contract.patient_id:
        return _reject(disposition, "patient_mismatch", "patient_id does not match snapshot")
    if contract.purpose != snapshot["purpose"]:
        return _reject(disposition, "purpose_mismatch", "purpose does not match issuance")

    stale = _snapshot_stale(store, tenant_id=principal.tenant_id, snapshot=snapshot)
    if stale:
        return _reject(disposition, stale, "snapshot no longer valid at producer boundary")

    # Producer copy of evidence is an untrusted hint only.
    if contract.authorized_evidence_snapshot:
        disposition.validation_results.append(
            ValidationResult("client_evidence_ignored", True, "server_snapshot_authoritative")
        )

    kind = (contract.producer_kind or "").strip().lower()
    if kind not in ("fixture", "model"):
        return _reject(disposition, "producer_kind", "fixture or model required for v2")

    if kind == "fixture":
        if not contract.producer_id.startswith("s3m.fixture."):
            return _reject(disposition, "fixture_identity", "fixture producer_id must use s3m.fixture.*")
        if contract.requested_model_id:
            disposition.validation_results.append(
                ValidationResult("model_id_ignored_for_fixture", True, "fixture path")
            )
    else:
        if not contract.requested_model_id:
            return _reject(disposition, "model_provenance", "model submission requires requested_model_id")
        prov = contract.model_run_provenance or {}
        if not str(prov.get("run_id") or "").strip():
            return _reject(disposition, "model_provenance", "missing model_run_provenance.run_id")
        if str(prov.get("model_id") or "") != contract.requested_model_id:
            return _reject(disposition, "model_provenance", "provenance model_id mismatch")
        verdict = evaluate_model_admission(contract.requested_model_id)
        disposition.validation_results.append(
            ValidationResult(
                "model_admitted",
                verdict.admitted,
                ";".join(verdict.reasons) or "ok",
            )
        )
        if not verdict.inference_allowed:
            disposition.materialize_candidates = False
            disposition.accept = True
            disposition.validation_results.append(
                ValidationResult("model_execution_blocked", True, "zero_candidates_required")
            )
            return disposition

    allowed_claims = allowed_claim_types_for_task(contract.bounded_task)
    finding_ids = {f.external_id for f in contract.candidate_findings}
    anchor_by_id = {str(a["anchor_id"]): a for a in snapshot["anchors"]}
    delivery = store.get_accepted_delivery_by_revision_key(
        tenant_id=principal.tenant_id, source_revision_key=str(snapshot["committed_revision_key"])
    )
    if delivery is None:
        return _reject(disposition, "delivery_missing", "cannot resolve snapshot delivery")

    source_id = str(delivery["source_id"])
    if not principal.allows_source(source_id):
        return _reject(disposition, "source_revoked", "principal lacks source grant")

    from src.medical.access_lifecycle.enforcement import assert_snapshot_reuse
    from src.medical.access_lifecycle.service import get_medx_access_lifecycle_service

    lifecycle = get_medx_access_lifecycle_service()
    if lifecycle.lifecycle_enabled_for(principal):
        try:
            assert_snapshot_reuse(
                lifecycle,
                principal=principal,
                patient_id=contract.patient_id,
                source_id=source_id,
                snapshot_id=contract.evidence_snapshot_id,
                purpose=contract.purpose,
            )
        except PermissionError:
            return _reject(disposition, "lifecycle_denied", "access lifecycle denied snapshot reuse")

    bundle = delivery["bundle"]
    edges_by_finding: Dict[str, List[Any]] = {fid: [] for fid in finding_ids}
    for edge in contract.citation_edges:
        if edge.from_finding_external_id not in finding_ids:
            return _reject(disposition, "orphan_edge", f"edge for unknown finding {edge.from_finding_external_id!r}")
        edges_by_finding[edge.from_finding_external_id].append(edge)

    for finding in contract.candidate_findings:
        claim_type = (finding.claim_type or "").strip()
        if claim_type not in allowed_claims:
            return _reject(disposition, "unsupported_claim_type", f"{claim_type!r} not allowed for task")

        safety = evaluate_clinical_output(finding.summary)
        disposition.validation_results.append(
            ValidationResult(
                f"clinical_safety:{finding.external_id}",
                safety.allowed,
                ";".join(safety.violations) or "ok",
            )
        )
        if not safety.allowed:
            return _reject(disposition, "clinical_safety", finding.external_id)

        if contract.abstention_reasons and finding.external_id:
            return _reject(disposition, "abstention_conflict", "candidates present while abstaining")

        related = edges_by_finding.get(finding.external_id) or []
        if not contract.abstention_reasons and not any(e.edge_type in _SUPPORTING_EDGE_TYPES for e in related):
            return _reject(disposition, "missing_citation", finding.external_id)

    for edge in contract.citation_edges:
        anchor_id = edge.to_anchor_id
        path_ref = edge.to_anchor_path
        if not anchor_id and not path_ref:
            return _reject(disposition, "citation_target", "edge lacks anchor reference")

        anchor: Optional[dict[str, Any]] = None
        if anchor_id:
            anchor = anchor_by_id.get(anchor_id)
            if anchor is None:
                return _reject(disposition, "unknown_anchor", str(anchor_id))
        elif path_ref:
            matches = [a for a in snapshot["anchors"] if str(a.get("resource_path") or "") == path_ref]
            if len(matches) != 1:
                return _reject(
                    disposition,
                    "ambiguous_locator",
                    f"path {path_ref!r} matched {len(matches)} anchors",
                )
            anchor = matches[0]

        assert anchor is not None
        if not principal.allows_source(str(anchor["source_namespace"])):
            return _reject(disposition, "source_revoked", str(anchor["source_namespace"]))

        if str(anchor["content_digest"]) != str(delivery["content_sha256"]):
            return _reject(disposition, "digest_mismatch", str(anchor["anchor_id"]))

        pointer = str((anchor.get("field_locator") or {}).get("json_pointer") or "")
        collisions = match_anchors_for_path(
            snapshot["anchors"],
            resource_path=str(anchor["resource_path"]),
            json_pointer=pointer,
        )
        if len(collisions) > 1:
            return _reject(disposition, "ambiguous_locator", f"{anchor['resource_path']}{pointer}")

        try:
            resolved = resolve_field_anchor(
                bundle,
                resource_type=str(anchor["resource_type"]),
                resource_id=str(anchor["resource_id"]),
                json_pointer=pointer,
            )
        except (KeyError, ValueError) as exc:
            return _reject(disposition, "locator_resolve_failed", str(exc))

        submitted = _match_submitted_anchor(contract, anchor=anchor)
        if submitted is not None:
            if submitted.content_sha256 != str(anchor["content_digest"]):
                return _reject(disposition, "incorrect_digest", submitted.path)
            if submitted.tenant_id != principal.tenant_id:
                return _reject(disposition, "tenant_mismatch", submitted.path)

        disposition.validation_results.append(
            ValidationResult(
                f"citation:{edge.from_finding_external_id}",
                True,
                f"resolved {resolved.resource_path}{pointer}={resolved.value!r}",
            )
        )

    dedupe = producer_submission_dedupe_key(contract)
    prior = store.find_producer_submission_by_dedupe(
        tenant_id=principal.tenant_id,
        snapshot_id=contract.evidence_snapshot_id,
        dedupe_key=dedupe,
    )
    if prior:
        return _reject(disposition, "duplicate_submission", prior)

    if contract.abstention_reasons:
        disposition.materialize_candidates = False
        disposition.validation_results.append(
            ValidationResult("abstention", True, ";".join(contract.abstention_reasons))
        )

    disposition.validation_results.append(ValidationResult("disposition", True, "accept"))
    return disposition


def _match_submitted_anchor(
    contract: SpecialistProducerContract, *, anchor: dict[str, Any]
) -> Optional[Any]:
    """Untrusted producer anchor hints — used only to detect digest / tenant tampering."""
    for submitted in contract.source_anchors:
        if submitted.resource_type != str(anchor.get("resource_type") or ""):
            continue
        if submitted.resource_id != str(anchor.get("resource_id") or ""):
            continue
        if submitted.source_id != str(anchor.get("source_namespace") or ""):
            continue
        if submitted.opaque_revision != str(anchor.get("opaque_revision") or ""):
            continue
        return submitted
    return None