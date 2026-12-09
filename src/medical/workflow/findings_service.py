"""Authorized findings workflow — redacts restricted evidence from API payloads."""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Any, Optional

from src.medical.pet.errors import MedxPetForbiddenError, MedxPetNotFoundError
from src.medical.pet.principal import MedxPrincipal
from src.medical.pet.service import PatientEvidenceService, get_patient_evidence_service, get_profile_store
from src.medical.workflow.repository import WorkflowRepository
from src.medical.workflow.synthetic_seed import seed_synthetic_imaging_workflow

_REVOKED_EVIDENCE_KEY = "S3M_MEDX_REVOKED_EVIDENCE_IDS"


def _revoked_ids() -> set[str]:
    raw = (os.environ.get(_REVOKED_EVIDENCE_KEY) or "").strip()
    if not raw:
        return set()
    return {part.strip() for part in raw.split(",") if part.strip()}


class FindingsWorkflowService:
    def __init__(
        self,
        evidence: PatientEvidenceService,
        repo: WorkflowRepository,
    ) -> None:
        self._evidence = evidence
        self._repo = repo

    def seed_demo(self, principal: MedxPrincipal, *, patient_id: str) -> dict[str, Any]:
        principal.require_patient(patient_id)
        return seed_synthetic_imaging_workflow(
            principal=principal,
            patient_id=patient_id,
            evidence_service=self._evidence,
            workflow_repo=self._repo,
        )

    def list_findings(self, principal: MedxPrincipal, *, patient_id: str) -> list[dict[str, Any]]:
        principal.require_patient(patient_id)
        rows = self._repo.list_findings(tenant_id=principal.tenant_id, patient_id=patient_id)
        return [self._public_finding_summary(r) for r in rows]

    def get_finding_detail(
        self, principal: MedxPrincipal, *, finding_id: str, at_revision_id: Optional[str] = None
    ) -> dict[str, Any]:
        if at_revision_id:
            detail = self._repo.get_finding_revision(
                tenant_id=principal.tenant_id, revision_id=at_revision_id
            )
        else:
            detail = self._repo.latest_finding_revision(tenant_id=principal.tenant_id, finding_id=finding_id)
        principal.require_patient(str(detail["patient_id"]))
        return self._authorized_finding_detail(principal, detail)

    def submit_review(
        self,
        principal: MedxPrincipal,
        *,
        finding_id: str,
        expected_revision_id: str,
        decision: str,
        reason: Optional[str] = None,
        evidence_viewed: Optional[list[str]] = None,
    ) -> dict[str, Any]:
        detail = self._repo.latest_finding_revision(tenant_id=principal.tenant_id, finding_id=finding_id)
        principal.require_patient(str(detail["patient_id"]))
        viewed = evidence_viewed or [e["evidence_revision_id"] for e in detail["edges"]]
        for rev_id in viewed:
            self._assert_evidence_access(principal, rev_id)
        return self._repo.append_review(
            tenant_id=principal.tenant_id,
            finding_id=finding_id,
            expected_revision_id=expected_revision_id,
            actor_id=principal.actor_id,
            decision=decision,
            reason=reason,
            evidence_viewed=viewed,
        )

    def _assert_evidence_access(self, principal: MedxPrincipal, revision_id: str) -> None:
        if revision_id in _revoked_ids():
            raise MedxPetForbiddenError(f"evidence revision {revision_id!r} access revoked")
        self._evidence.get_revision_for_authorization(principal, revision_id=revision_id)

    def _authorized_finding_detail(self, principal: MedxPrincipal, detail: dict[str, Any]) -> dict[str, Any]:
        edges_out: list[dict[str, Any]] = []
        for edge in detail["edges"]:
            rev_id = str(edge["evidence_revision_id"])
            if rev_id in _revoked_ids():
                raise MedxPetForbiddenError("dependent evidence access revoked")
            try:
                rev = self._evidence.get_revision_for_authorization(principal, revision_id=rev_id)
            except MedxPetNotFoundError:
                raise MedxPetForbiddenError("dependent evidence not accessible") from None
            payload = rev["payload"]
            excerpt: Optional[str] = None
            loc = edge["locator"]
            if loc.get("kind") == "text_span" and isinstance(payload, dict):
                field = str(loc.get("passage_field") or "body")
                text = str(payload.get(field) or "")
                excerpt = text[int(loc["start"]) : int(loc["end"])]
            edges_out.append(
                {
                    "edge_id": edge["edge_id"],
                    "relationship": edge["relationship"],
                    "evidence_revision_id": rev_id,
                    "locator": loc,
                    "citation_validation": edge["citation_validation"],
                    "cited_excerpt": excerpt,
                    "evidence_upstream_version": rev.get("upstream_version"),
                }
            )
        return {
            "finding_id": detail["finding_id"],
            "revision_id": detail["revision_id"],
            "revision_number": detail["revision_number"],
            "claim_type": detail["claim_type"],
            "claim": detail["claim"],
            "producer_id": detail["producer_id"],
            "producer_version": detail["producer_version"],
            "scope": detail["scope"],
            "policy_version": detail["policy_version"],
            "lifecycle_state": detail["lifecycle_state"],
            "commit_seq": detail["commit_seq"],
            "finding_kind": self._finding_kind(detail["finding_id"]),
            "edges": edges_out,
            "reviews": self._repo.list_reviews(tenant_id=principal.tenant_id, finding_id=detail["finding_id"]),
        }

    def _finding_kind(self, finding_id: str) -> str:
        row = self._evidence._store.connection.execute(
            "SELECT finding_kind FROM findings WHERE finding_id=? LIMIT 1;",
            (finding_id,),
        ).fetchone()
        return str(row["finding_kind"]) if row else "clinical"

    @staticmethod
    def _public_finding_summary(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "finding_id": row["finding_id"],
            "finding_kind": row.get("finding_kind"),
            "latest_revision_id": row["latest_revision_id"],
            "revision_number": row["revision_number"],
            "lifecycle_state": row["lifecycle_state"],
            "claim_type": row["claim_type"],
            "commit_seq": row["commit_seq"],
        }


@lru_cache(maxsize=1)
def get_findings_workflow_service() -> FindingsWorkflowService:
    evidence = get_patient_evidence_service()
    return FindingsWorkflowService(evidence, WorkflowRepository(get_profile_store()))