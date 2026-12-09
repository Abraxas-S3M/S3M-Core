"""Cohort definition lifecycle and execution service."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from src.medical.cohort.adapter import Atlas3LocalCohortAdapter
from src.medical.cohort.constants import CONTRACT_VERSION
from src.medical.cohort.engine import execute_cohort_local
from src.medical.cohort.errors import MedxCohortForbiddenError, MedxCohortStateError, MedxCohortValidationError
from src.medical.cohort.models import ApprovalStatus, CohortDefinitionBody, CohortDefinitionRecord, CohortRunRecord
from src.medical.cohort.policy import load_cohort_policy, validate_definition_body
from src.medical.cohort.principal import MedxResearchPrincipal, ResearchDataPermission
from src.medical.cohort.query_dsl import compile_query_digest
from src.medical.cohort.store import CohortStore, new_definition_id, new_run_id
from src.medical.cohort.synthetic_datasets import comparability_report, site_alpha_snapshot, site_beta_snapshot


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class MedxCohortService:
    def __init__(self, store: CohortStore, *, adapter: Atlas3LocalCohortAdapter | None = None) -> None:
        self._store = store
        self._adapter = adapter or Atlas3LocalCohortAdapter()

    def create_definition_draft(
        self,
        principal: MedxResearchPrincipal,
        *,
        body: CohortDefinitionBody,
        compatible_data_profile_version: str,
        definition_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        principal.require_permission(ResearchDataPermission.DEFINE_DRAFT)
        if not principal.purpose_matches(body.study_purpose):
            raise MedxCohortForbiddenError("study_purpose does not match research identity declaration")
        validate_definition_body(body)
        did = definition_id or new_definition_id()
        version = self._store.latest_version(did) + 1
        record = CohortDefinitionRecord(
            definition_id=did,
            version=version,
            tenant_id=principal.tenant_id,
            study_identity_id=principal.study_identity_id,
            author_actor_id=principal.actor_id,
            reviewer_actor_id=None,
            approval_status=ApprovalStatus.DRAFT,
            compatible_data_profile_version=compatible_data_profile_version,
            body=body,
            superseded_by_version=None,
            created_at=_utc_now(),
            contract_version=CONTRACT_VERSION,
        )
        self._store.insert_definition(record)
        return {"definition": record.to_dict(), "query_digest": compile_query_digest(body.declarative_query)}

    def submit_for_review(
        self,
        principal: MedxResearchPrincipal,
        *,
        definition_id: str,
        version: int,
    ) -> Dict[str, Any]:
        principal.require_permission(ResearchDataPermission.DEFINE_DRAFT)
        rec = self._require_definition(definition_id, version)
        if rec.author_actor_id != principal.actor_id:
            raise MedxCohortForbiddenError("only author may submit draft for review")
        if rec.approval_status != ApprovalStatus.DRAFT:
            raise MedxCohortStateError("only draft definitions may enter review")
        self._store.update_definition_status(
            definition_id=definition_id,
            version=version,
            approval_status=ApprovalStatus.PENDING_REVIEW,
        )
        return {"definition_id": definition_id, "version": version, "approval_status": ApprovalStatus.PENDING_REVIEW.value}

    def approve_definition(
        self,
        principal: MedxResearchPrincipal,
        *,
        definition_id: str,
        version: int,
    ) -> Dict[str, Any]:
        principal.require_permission(ResearchDataPermission.REVIEW_DEFINITION)
        rec = self._require_definition(definition_id, version)
        if rec.approval_status != ApprovalStatus.PENDING_REVIEW:
            raise MedxCohortStateError("only pending_review definitions may be approved")
        self._store.update_definition_status(
            definition_id=definition_id,
            version=version,
            approval_status=ApprovalStatus.APPROVED,
            reviewer_actor_id=principal.actor_id,
        )
        return {"definition_id": definition_id, "version": version, "approval_status": ApprovalStatus.APPROVED.value}

    def retire_definition(
        self,
        principal: MedxResearchPrincipal,
        *,
        definition_id: str,
        version: int,
    ) -> Dict[str, Any]:
        principal.require_permission(ResearchDataPermission.REVIEW_DEFINITION)
        rec = self._require_definition(definition_id, version)
        if rec.approval_status not in (ApprovalStatus.APPROVED, ApprovalStatus.PENDING_REVIEW):
            raise MedxCohortStateError("cannot retire from current status")
        self._store.update_definition_status(
            definition_id=definition_id,
            version=version,
            approval_status=ApprovalStatus.RETIRED,
            reviewer_actor_id=principal.actor_id,
        )
        return {"definition_id": definition_id, "version": version, "approval_status": ApprovalStatus.RETIRED.value}

    def supersede_with_new_version(
        self,
        principal: MedxResearchPrincipal,
        *,
        definition_id: str,
        old_version: int,
        new_body: CohortDefinitionBody,
        compatible_data_profile_version: str,
    ) -> Dict[str, Any]:
        principal.require_permission(ResearchDataPermission.DEFINE_DRAFT)
        old = self._require_definition(definition_id, old_version)
        if old.approval_status != ApprovalStatus.APPROVED:
            raise MedxCohortStateError("only approved definitions are superseded")
        created = self.create_definition_draft(
            principal,
            body=new_body,
            compatible_data_profile_version=compatible_data_profile_version,
            definition_id=definition_id,
        )
        new_version = int(created["definition"]["version"])
        self._store.update_definition_status(
            definition_id=definition_id,
            version=old_version,
            approval_status=ApprovalStatus.SUPERSEDED,
            superseded_by_version=new_version,
        )
        self.submit_for_review(principal, definition_id=definition_id, version=new_version)
        return created

    def execute_run(
        self,
        principal: MedxResearchPrincipal,
        *,
        definition_id: str,
        version: int,
        site_id: str,
        data_checkpoint_id: str,
        trial_mode: bool = False,
        temporal_cutoff_days: Optional[int] = None,
    ) -> Dict[str, Any]:
        principal.require_permission(ResearchDataPermission.EXECUTE_APPROVED)
        rec = self._require_definition(definition_id, version)
        if rec.approval_status != ApprovalStatus.APPROVED:
            raise MedxCohortStateError("cohort run requires approved definition version")
        if not principal.purpose_matches(rec.body.study_purpose):
            raise MedxCohortForbiddenError("study purpose mismatch for execution")
        if trial_mode:
            principal.require_permission(ResearchDataPermission.TRIAL_INSPECT)

        result = self._adapter.run_local(
            body=rec.body,
            site_id=site_id,
            data_checkpoint_id=data_checkpoint_id,
            compatible_data_profile_version=rec.compatible_data_profile_version,
            temporal_cutoff_days=temporal_cutoff_days,
        )

        run = CohortRunRecord(
            run_id=new_run_id(),
            definition_id=definition_id,
            definition_version=version,
            tenant_id=principal.tenant_id,
            site_id=site_id,
            data_checkpoint_id=data_checkpoint_id,
            trial_mode=trial_mode,
            result=result,
            executed_at=_utc_now(),
            executed_by_actor_id=principal.actor_id,
        )
        self._store.insert_run(run)
        payload = run.to_dict()
        if not trial_mode:
            payload["result"] = {
                k: v
                for k, v in payload["result"].items()
                if k not in ("trial_inspection",)
            }
            payload["result"]["trial_inspection_redacted"] = True
        return payload

    def check_cross_site_comparability(self) -> Dict[str, Any]:
        return comparability_report(site_alpha_snapshot(), site_beta_snapshot())

    def list_definition_versions(self, definition_id: str) -> List[Dict[str, Any]]:
        return [r.to_dict() for r in self._store.list_versions(definition_id)]

    def compiler_determinism_check(
        self,
        *,
        body: CohortDefinitionBody,
        site_id: str,
        compatible_data_profile_version: str,
        data_checkpoint_id: str,
    ) -> Dict[str, Any]:
        validate_definition_body(body)
        d1 = compile_query_digest(body.declarative_query)
        d2 = compile_query_digest(body.declarative_query)
        fp1 = self._adapter.determinism_fingerprint(site_id=site_id, body=body)
        fp2 = self._adapter.determinism_fingerprint(site_id=site_id, body=body)
        r1 = execute_cohort_local(
            body=body,
            site_id=site_id,
            data_checkpoint_id=data_checkpoint_id,
            compatible_data_profile_version=compatible_data_profile_version,
        )
        r2 = execute_cohort_local(
            body=body,
            site_id=site_id,
            data_checkpoint_id=data_checkpoint_id,
            compatible_data_profile_version=compatible_data_profile_version,
        )
        return {
            "digest_stable": d1 == d2,
            "fingerprint_stable": fp1 == fp2,
            "aggregates_stable": r1.aggregates == r2.aggregates,
            "denominator_stable": r1.denominator_eligible == r2.denominator_eligible,
        }

    def validate_unsupported_query(self, query: Dict[str, Any]) -> None:
        from src.medical.cohort.query_dsl import validate_declarative_query

        try:
            validate_declarative_query(query)
        except MedxCohortValidationError:
            raise
        if "sql" in str(query).lower() or query.get("raw_sql"):
            raise MedxCohortValidationError("ad hoc SQL execution is prohibited")

    def _require_definition(self, definition_id: str, version: int) -> CohortDefinitionRecord:
        rec = self._store.get_definition(definition_id, version)
        if not rec:
            raise MedxCohortValidationError(f"unknown definition {definition_id!r} version {version}")
        return rec