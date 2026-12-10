"""Patient identity binding intake, conflict detection, and reviewed corrections."""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any, Dict, List, Optional

from src.medical.pet.errors import MedxPetConflictError, MedxPetForbiddenError, MedxPetStaleWriteError
from src.medical.pet.identity_binding.access import historical_view_for_patient, restricted_queue_payload
from src.medical.pet.identity_binding.fixtures import SYNTHETIC_TENANT
from src.medical.pet.identity_binding.impact import IdentityCorrectionImpactService
from src.medical.pet.identity_binding.models import (
    IdentityEvidence,
    IdentityReviewView,
    PatientIdentityDecision,
    SourcePatientIdentityKey,
)
from src.medical.pet.identity_binding.store import PatientIdentityBindingStore
from src.medical.pet.principal import MedxPrincipal
from src.medical.pet.service import resolve_profile_db_path
from src.medical.pet.store import PatientEvidenceStore
from src.medical.workflow.change_brief_service import get_medx_change_brief_service


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _new_decision_id() -> str:
    return f"iddec-{uuid.uuid4().hex[:12]}"


class IdentityBindingError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class PatientIdentityBindingService:
    """Versioned MPI bindings with pending intake and explicit reviewer commands."""

    def __init__(
        self,
        evidence_store: Optional[PatientEvidenceStore] = None,
        binding_store: Optional[PatientIdentityBindingStore] = None,
    ) -> None:
        self._pet = evidence_store or PatientEvidenceStore(resolve_profile_db_path())
        self._store = binding_store or PatientIdentityBindingStore(self._pet)
        self._impact = IdentityCorrectionImpactService(self._store)

    @property
    def pet_store(self) -> PatientEvidenceStore:
        return self._pet

    @property
    def binding_store(self) -> PatientIdentityBindingStore:
        return self._store

    def _require_tenant(self, principal: MedxPrincipal, tenant_id: str) -> None:
        if principal.tenant_id != tenant_id:
            raise MedxPetForbiddenError("tenant scope denied for identity operation")

    def _key_from_dict(self, raw: Dict[str, str]) -> SourcePatientIdentityKey:
        return SourcePatientIdentityKey(
            tenant_id=str(raw["tenant_id"]),
            assigning_authority=str(raw["assigning_authority"]),
            source_namespace=str(raw["source_namespace"]),
            source_identifier=str(raw["source_identifier"]),
        )

    def propose_mapping(
        self,
        principal: MedxPrincipal,
        *,
        identity_key: Dict[str, str],
        internal_patient_id: str,
        evidence: Dict[str, Any],
        effective_time: Optional[str] = None,
        intake_key: Optional[str] = None,
        source_adapter_id: Optional[str] = None,
        authoritative: bool = False,
    ) -> Dict[str, Any]:
        """
        Register a mapping version. Weak evidence → pending intake + restricted queue row.
        Conflicts with a confirmed mapping for the same source id → conflict record.
        """
        key = self._key_from_dict(identity_key)
        self._require_tenant(principal, key.tenant_id)
        principal.require_patient(internal_patient_id)
        self._pet.ensure_patient(tenant_id=key.tenant_id, patient_id=internal_patient_id)

        evidence_payload = dict(evidence)
        if intake_key:
            evidence_payload["intake_key"] = intake_key
        if source_adapter_id:
            evidence_payload["source_adapter_id"] = source_adapter_id

        sufficient = authoritative or self._evidence_sufficient(evidence_payload)
        kid = self._store.ensure_identity_key(key)
        current = self._store.get_current_mapping_for_key(kid)

        if current and current.status == "confirmed" and current.internal_patient_id != internal_patient_id:
            evidence_id = self._store.queue_intake_evidence(
                tenant_id=key.tenant_id,
                payload=restricted_queue_payload(evidence_payload),
                scope_state="restricted",
                identity_key_id=None,
                intake_key=intake_key,
                source_adapter_id=source_adapter_id,
            )
            conflict_id = self._store.record_conflict(
                identity_key_id=kid,
                existing_mapping_version_id=current.mapping_version_id,
                attempted_internal_patient_id=internal_patient_id,
                evidence_intake_id=evidence_id,
            )
            pending = self._store.insert_mapping_version(
                identity_key_id=kid,
                key=key,
                internal_patient_id=internal_patient_id,
                evidence=evidence_payload,
                effective_time=effective_time or _utc_now(),
                status="pending",
                prior_mapping_version_id=current.mapping_version_id,
            )
            return {
                "outcome": "conflict",
                "conflict_id": conflict_id,
                "pending_mapping": pending.to_dict(),
                "restricted_evidence_id": evidence_id,
            }

        status = "confirmed" if sufficient else "pending"
        mapping = self._store.insert_mapping_version(
            identity_key_id=kid,
            key=key,
            internal_patient_id=internal_patient_id,
            evidence=evidence_payload,
            effective_time=effective_time or _utc_now(),
            status=status,
            prior_mapping_version_id=current.mapping_version_id if current else None,
        )

        restricted_id: Optional[str] = None
        if not sufficient:
            restricted_id = self._store.queue_intake_evidence(
                tenant_id=key.tenant_id,
                payload=restricted_queue_payload(evidence_payload),
                scope_state="restricted",
                identity_key_id=kid,
                intake_key=intake_key,
                source_adapter_id=source_adapter_id,
            )

        return {
            "outcome": status,
            "mapping": mapping.to_dict(),
            "restricted_evidence_id": restricted_id,
        }

    def resolve_for_intake(
        self,
        principal: MedxPrincipal,
        *,
        identity_key: Dict[str, str],
        proposed_internal_patient_id: str,
        evidence: Dict[str, Any],
        intake_key: Optional[str] = None,
        source_adapter_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """FHIR / feed intake calls this before binding clinical resources to a patient."""
        key = self._key_from_dict(identity_key)
        confirmed = self._store.resolve_confirmed_internal_patient(key)
        if confirmed:
            if confirmed != proposed_internal_patient_id:
                return {
                    "resolved_patient_id": None,
                    "intake_state": "conflict",
                    "detail": "confirmed mapping points to a different internal patient",
                    "confirmed_patient_id": confirmed,
                }
            return {
                "resolved_patient_id": confirmed,
                "intake_state": "confirmed",
                "detail": "existing confirmed binding",
            }
        proposal = self.propose_mapping(
            principal,
            identity_key=identity_key,
            internal_patient_id=proposed_internal_patient_id,
            evidence=evidence,
            intake_key=intake_key,
            source_adapter_id=source_adapter_id,
            authoritative=False,
        )
        if proposal.get("outcome") == "conflict":
            return {
                "resolved_patient_id": None,
                "intake_state": "pending_identity_review",
                "proposal": proposal,
            }
        if proposal.get("outcome") == "pending":
            return {
                "resolved_patient_id": None,
                "intake_state": "pending_identity",
                "proposal": proposal,
            }
        return {
            "resolved_patient_id": proposed_internal_patient_id,
            "intake_state": "confirmed",
            "proposal": proposal,
        }

    def confirm_binding(
        self,
        principal: MedxPrincipal,
        *,
        mapping_version_id: str,
        expected_version: int,
        reviewer_id: str,
        reason_code: str = "reviewer_confirmed",
    ) -> Dict[str, Any]:
        mapping = self._store.get_mapping_version(mapping_version_id)
        self._require_tenant(principal, mapping.tenant_id)
        principal.require_patient(mapping.internal_patient_id)
        self._store.verify_expected_version(mapping_version_id, expected_version)
        if not self._store.try_acquire_decision_lock(mapping_version_id):
            raise MedxPetConflictError("concurrent identity decision in progress")

        decision = PatientIdentityDecision(
            decision_id=_new_decision_id(),
            mapping_version_id=mapping_version_id,
            tenant_id=mapping.tenant_id,
            action="confirm",
            reviewer_id=reviewer_id,
            reason_code=reason_code,
            expected_version=expected_version,
            recorded_at=_utc_now(),
        )
        self._store.insert_decision(decision)
        self._store.update_mapping_status(mapping_version_id, "confirmed")
        for conflict in self._store.open_conflicts_for_key(mapping.identity_key_id):
            self._store.resolve_conflict(int(conflict["conflict_id"]), decision.decision_id)
        evidence_rows = self._store.list_restricted_intake(mapping.tenant_id)
        for row in evidence_rows:
            if row.get("identity_key_id") == mapping.identity_key_id:
                self._store.establish_intake_scope(str(row["evidence_intake_id"]), mapping.identity_key_id)
        return {"decision": decision.to_dict(), "mapping": self._store.get_mapping_version(mapping_version_id).to_dict()}

    def retire_binding(
        self,
        principal: MedxPrincipal,
        *,
        mapping_version_id: str,
        expected_version: int,
        reviewer_id: str,
        reason_code: str = "reviewer_retired",
    ) -> Dict[str, Any]:
        mapping = self._store.get_mapping_version(mapping_version_id)
        self._require_tenant(principal, mapping.tenant_id)
        principal.require_patient(mapping.internal_patient_id)
        self._store.verify_expected_version(mapping_version_id, expected_version)
        decision = PatientIdentityDecision(
            decision_id=_new_decision_id(),
            mapping_version_id=mapping_version_id,
            tenant_id=mapping.tenant_id,
            action="retire",
            reviewer_id=reviewer_id,
            reason_code=reason_code,
            expected_version=expected_version,
            recorded_at=_utc_now(),
        )
        self._store.insert_decision(decision)
        self._store.update_mapping_status(mapping_version_id, "retired")
        return {"decision": decision.to_dict(), "mapping": self._store.get_mapping_version(mapping_version_id).to_dict()}

    def correct_binding(
        self,
        principal: MedxPrincipal,
        *,
        mapping_version_id: str,
        expected_version: int,
        reviewer_id: str,
        correction_internal_patient_id: str,
        reason_code: str = "reviewer_corrected",
        evidence: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Move a source identifier to the correct internal patient; mark downstream reprocess."""
        mapping = self._store.get_mapping_version(mapping_version_id)
        self._require_tenant(principal, mapping.tenant_id)
        principal.require_patient(mapping.internal_patient_id)
        principal.require_patient(correction_internal_patient_id)
        self._store.verify_expected_version(mapping_version_id, expected_version)

        prior_patient = mapping.internal_patient_id
        if prior_patient == correction_internal_patient_id:
            raise IdentityBindingError("noop_correction", "correction patient unchanged")

        self._pet.ensure_patient(tenant_id=mapping.tenant_id, patient_id=correction_internal_patient_id)
        key = SourcePatientIdentityKey(
            tenant_id=mapping.tenant_id,
            assigning_authority=mapping.assigning_authority,
            source_namespace=mapping.source_namespace,
            source_identifier=mapping.source_identifier,
        )
        new_mapping = self._store.insert_mapping_version(
            identity_key_id=mapping.identity_key_id,
            key=key,
            internal_patient_id=correction_internal_patient_id,
            evidence=evidence or mapping.evidence,
            effective_time=_utc_now(),
            status="confirmed",
            prior_mapping_version_id=mapping_version_id,
        )
        self._store.update_mapping_status(mapping_version_id, "superseded")

        decision = PatientIdentityDecision(
            decision_id=_new_decision_id(),
            mapping_version_id=mapping_version_id,
            tenant_id=mapping.tenant_id,
            action="correct",
            reviewer_id=reviewer_id,
            reason_code=reason_code,
            expected_version=expected_version,
            recorded_at=_utc_now(),
            correction_internal_patient_id=correction_internal_patient_id,
            new_mapping_version_id=new_mapping.mapping_version_id,
        )
        self._store.insert_decision(decision)

        impacts = self._impact.scan_downstream(
            decision_id=decision.decision_id,
            prior_patient_id=prior_patient,
            new_patient_id=correction_internal_patient_id,
            pet_conn=self._pet.connection,
            tenant_id=mapping.tenant_id,
            source_namespace=mapping.source_namespace,
        )
        self._emit_change_brief(prior_patient, decision, new_mapping.internal_patient_id)

        for conflict in self._store.open_conflicts_for_key(mapping.identity_key_id):
            self._store.resolve_conflict(int(conflict["conflict_id"]), decision.decision_id)

        return {
            "decision": decision.to_dict(),
            "superseded_mapping_id": mapping_version_id,
            "new_mapping": new_mapping.to_dict(),
            "reprocess_items": [i.to_dict() for i in impacts],
        }

    def reviewer_view(
        self,
        principal: MedxPrincipal,
        *,
        mapping_version_id: str,
        conflict_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        mapping = self._store.get_mapping_version(mapping_version_id)
        self._require_tenant(principal, mapping.tenant_id)
        principal.require_patient(mapping.internal_patient_id)

        original: Optional[Dict[str, Any]] = None
        if mapping.prior_mapping_version_id:
            original = self._store.get_mapping_version(mapping.prior_mapping_version_id).to_dict()

        downstream = [
            i.to_dict()
            for i in self._store.list_reprocess_for_patient(
                mapping.internal_patient_id, states=("pending", "in_progress")
            )
        ]
        audit = self._store.list_decisions_for_key(mapping.identity_key_id)

        disclosure = {
            "mode": "identity_review_queue",
            "cross_patient_evidence_withheld": True,
            "peer_patients_redacted": True,
        }
        view = IdentityReviewView(
            conflict_id=str(conflict_id) if conflict_id is not None else None,
            identity_key=SourcePatientIdentityKey(
                tenant_id=mapping.tenant_id,
                assigning_authority=mapping.assigning_authority,
                source_namespace=mapping.source_namespace,
                source_identifier=mapping.source_identifier,
            ).to_dict(),
            original_mapping=original,
            proposed_mapping=mapping.to_dict(),
            downstream_impact=downstream,
            audit_trail=audit,
            evidence_disclosure=disclosure,
        )
        return view.to_dict()

    def patient_authorized_chart(
        self,
        principal: MedxPrincipal,
        *,
        internal_patient_id: str,
        peer_patient_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Current PET evidence heads visible to an authorized viewer after corrections."""
        principal.require_patient(internal_patient_id)
        mappings = self._store.bindings_for_internal_patient(
            principal.tenant_id, internal_patient_id, status="confirmed"
        )
        evidence = self._pet.current_evidence_for_patient(
            tenant_id=principal.tenant_id, patient_id=internal_patient_id
        )
        excluded_heads = self._excluded_revision_ids(internal_patient_id)
        filtered = [row for row in evidence if str(row.get("revision_id")) not in excluded_heads]
        return historical_view_for_patient(
            internal_patient_id=internal_patient_id,
            mappings=mappings,
            resource_rows=filtered,
            peer_patient_id=peer_patient_id,
        )

    def _excluded_revision_ids(self, patient_id: str) -> set[str]:
        items = self._store.list_reprocess_for_patient(
            patient_id, states=("pending", "in_progress", "failed")
        )
        return {
            item.object_id
            for item in items
            if item.object_type == "source_revision"
        }

    def audit_explanation(self, identity_key_id: int) -> Dict[str, Any]:
        history = self._store.list_mapping_history(identity_key_id)
        decisions = self._store.list_decisions_for_key(identity_key_id)
        return {
            "mapping_versions": [m.to_dict() for m in history],
            "decisions": decisions,
            "synthetic_label": "SYNTHETIC_IDENTITY_AUDIT_TRAIL",
        }

    def identity_review_queue(self, principal: MedxPrincipal) -> List[Dict[str, Any]]:
        self._require_tenant(principal, principal.tenant_id)
        rows = self._store.list_restricted_intake(principal.tenant_id)
        return [
            {
                "evidence_intake_id": row["evidence_intake_id"],
                "scope_state": row["scope_state"],
                "payload": restricted_queue_payload(row["payload"]),
                "intake_key": row.get("intake_key"),
            }
            for row in rows
        ]

    def complete_reprocess(self, reprocess_id: str) -> Dict[str, Any]:
        self._impact.complete_reprocess(reprocess_id)
        return {"reprocess_id": reprocess_id, "state": "complete"}

    def retry_interrupted_reprocessing(self, patient_id: str) -> List[Dict[str, object]]:
        return self._impact.retry_interrupted(patient_id)

    def _evidence_sufficient(self, evidence: Dict[str, Any]) -> bool:
        required = ("given_name_hash", "family_name_hash", "birth_date")
        return all(evidence.get(k) for k in required)

    def _emit_change_brief(
        self, prior_patient: str, decision: PatientIdentityDecision, new_patient: str
    ) -> None:
        try:
            svc = get_medx_change_brief_service()
            amendment_id = hashlib.sha256(decision.decision_id.encode()).hexdigest()[:24]
            svc.store.record_identity_correction_brief(
                amendment_id=amendment_id,
                prior_patient_id=prior_patient,
                new_patient_id=new_patient,
                decision_id=decision.decision_id,
                summary=(
                    f"Identity correction {decision.decision_id}: source binding moved "
                    f"from {prior_patient} to {new_patient}; downstream artifacts queued for reprocess."
                ),
            )
        except AttributeError:
            # Workflow store may be absent in unit tests — identity audit still durable in PET DB.
            pass


@lru_cache(maxsize=1)
def get_patient_identity_binding_service() -> PatientIdentityBindingService:
    from src.medical.pet.service import get_profile_store

    return PatientIdentityBindingService(evidence_store=get_profile_store())