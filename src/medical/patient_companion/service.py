"""Patient companion service — PET evidence intake, review gate, discrepancy surfacing."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from functools import lru_cache
from typing import Any, Optional

from fastapi import HTTPException

from src.medical.patient_companion.binding import VerifiedPatientBinding, resolve_verified_binding
from src.medical.patient_companion.constants import (
    CONTRIBUTION_CORRECTION,
    CONTRIBUTION_HOME_MEASUREMENT,
    CONTRIBUTION_SYMPTOM_DIARY,
    EVIDENCE_ROLE_DEVICE_MEASUREMENT,
    EVIDENCE_ROLE_PATIENT_SUBMISSION,
    REVIEW_PENDING,
    SOURCE_PATIENT_COMPANION,
    SUBMISSION_RECEIVED,
    SUBMISSION_VALIDATION_FAILED,
)
from src.medical.patient_companion.models import ClinicianReviewRequest, ContributionSubmitRequest
from src.medical.patient_companion.store import PatientContributionStore
from src.medical.pet.baseline_store import get_pet_baseline_store, migrate_pet_schema
from src.medical.pet.observation_models import ObservationLifecycle, VersionedNumericObservation
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.principal import MedxWorkflowPrincipal


@dataclass
class DiscrepancyNote:
    observation_key: str
    patient_value: str
    patient_unit: str
    clinic_value: Optional[str]
    clinic_unit: Optional[str]
    message: str


class PatientCompanionService:
    def __init__(self, store: Optional[PatientContributionStore] = None) -> None:
        self._store = store or PatientContributionStore()

    def session_payload(self, principal: MedxWorkflowPrincipal) -> dict[str, Any]:
        binding = resolve_verified_binding(principal)
        from src.medical.patient_companion.locale import is_rtl, patient_ui_strings
        from src.medical.patient_companion.messaging_service import get_patient_messaging_service

        language = get_patient_messaging_service().get_language_preference(binding.patient_id)
        return {
            "synthetic": True,
            "session_scope": "patient_companion",
            "binding_id": binding.binding_id,
            "patient_id": binding.patient_id,
            "actor_id": principal.actor_id,
            "tenant_id": principal.tenant_id,
            "capabilities": sorted(c.value for c in principal.capabilities),
            "language_preference": language,
            "layout_direction": "rtl" if is_rtl(language) else "ltr",
            "ui_strings": patient_ui_strings(language),
        }

    def list_contributions(self, principal: MedxWorkflowPrincipal) -> list[dict[str, Any]]:
        binding = resolve_verified_binding(principal)
        return self._store.list_for_patient(tenant_id=binding.tenant_id, patient_id=binding.patient_id)

    def get_contribution(
        self, principal: MedxWorkflowPrincipal, *, contribution_id: str
    ) -> dict[str, Any]:
        binding = resolve_verified_binding(principal)
        latest = self._store.latest_revision(contribution_id=contribution_id)
        if latest is None or self._patient_mismatch(binding, latest):
            raise HTTPException(status_code=404, detail="contribution_not_found")
        history = self._store.revision_history(contribution_id=contribution_id)
        reviews = []
        for rev in history:
            reviews.extend(self._store.reviews_for_revision(revision_id=rev["revision_id"]))
        return {"contribution_id": contribution_id, "revisions": history, "reviews": reviews}

    def submit(
        self, principal: MedxWorkflowPrincipal, req: ContributionSubmitRequest
    ) -> dict[str, Any]:
        binding = resolve_verified_binding(principal)
        # Browser-supplied patient_id is ignored for authorization (may be logged as ignored).
        _ignored_patient = (req.patient_id or "").strip()

        existing = self._store.get_by_client_request(
            tenant_id=binding.tenant_id,
            actor_id=principal.actor_id,
            client_request_id=req.client_request_id,
        )
        if existing is not None:
            return {"idempotent_replay": True, "revision": self._store._public_revision(existing)}

        try:
            body = req.body_for_type()
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        validation_errors: list[str] = []
        submission_status = SUBMISSION_RECEIVED
        review_status = REVIEW_PENDING
        pet_revision_id: Optional[str] = None
        targets_id: Optional[str] = None
        contribution_id: Optional[str] = None
        device_label: Optional[str] = None

        if req.contribution_type == CONTRIBUTION_HOME_MEASUREMENT:
            pet_revision_id, validation_errors = self._intake_home_measurement(
                binding=binding, req=req, body=body
            )
            device_label = str(body.get("device_label") or "")
            if validation_errors:
                submission_status = SUBMISSION_VALIDATION_FAILED

        elif req.contribution_type == CONTRIBUTION_CORRECTION:
            targets_id = str(body["targets_contribution_id"])
            target = self._store.latest_revision(contribution_id=targets_id)
            if target is None or self._patient_mismatch(binding, target):
                raise HTTPException(status_code=404, detail="correction_target_not_found")
            contribution_id = targets_id
            corrected_value = body.get("corrected_value")
            corrected_unit = body.get("corrected_unit")
            if corrected_value and corrected_unit:
                pet_revision_id, validation_errors = self._intake_home_measurement(
                    binding=binding,
                    req=req,
                    body={
                        "loinc_code": body.get("loinc_code") or "4548-4",
                        "value": corrected_value,
                        "unit": corrected_unit,
                        "device_label": target.get("device_label") or "",
                        "stated_source": req.stated_source,
                    },
                    observation_key_suffix=f"corr-{req.client_request_id[:8]}",
                    predecessor_revision_id=target.get("pet_revision_id"),
                )

        revision = self._store.append_revision(
            tenant_id=binding.tenant_id,
            patient_id=binding.patient_id,
            actor_id=principal.actor_id,
            contribution_id=contribution_id,
            contribution_type=req.contribution_type,
            client_request_id=req.client_request_id,
            occurred_at=req.occurred_at,
            stated_source=req.stated_source,
            device_label=device_label,
            payload=body,
            submission_status=submission_status,
            review_status=review_status,
            targets_contribution_id=targets_id,
            pet_revision_id=pet_revision_id,
            validation_errors=validation_errors,
        )
        discrepancies = self._discrepancies_for_revision(binding, revision)
        out = {"idempotent_replay": False, "revision": revision, "ignored_body_patient_id": _ignored_patient or None}
        if discrepancies:
            out["discrepancies"] = [d.__dict__ for d in discrepancies]
        return out

    def clinician_list(
        self, principal: MedxWorkflowPrincipal, *, patient_id: str
    ) -> list[dict[str, Any]]:
        if not principal.has_capability(MedxCapability.REVIEW):
            raise HTTPException(status_code=403, detail="medx:review_required")
        if not principal.allows_patient(patient_id):
            raise HTTPException(status_code=403, detail="Patient access denied")
        items = self._store.list_for_patient(tenant_id=principal.tenant_id, patient_id=patient_id)
        return [self._clinician_view_item(principal, item) for item in items]

    def clinician_review(
        self,
        principal: MedxWorkflowPrincipal,
        *,
        revision_id: str,
        body: ClinicianReviewRequest,
    ) -> dict[str, Any]:
        if not principal.has_capability(MedxCapability.REVIEW):
            raise HTTPException(status_code=403, detail="medx:review_required")
        rev = self._store.get_revision(tenant_id=principal.tenant_id, revision_id=revision_id)
        if rev is None:
            raise HTTPException(status_code=404, detail="revision_not_found")
        if not principal.allows_patient(str(rev.get("patient_id") or "")):
            raise HTTPException(status_code=403, detail="Patient access denied")
        if body.expected_revision_id != revision_id:
            raise HTTPException(status_code=409, detail="stale_revision")
        review = self._store.record_review(
            revision_id=revision_id,
            tenant_id=principal.tenant_id,
            clinician_actor_id=principal.actor_id,
            decision=body.decision,
            reason=body.reason,
            verify_for_calculation=body.verify_for_calculation,
        )
        if body.verify_for_calculation and rev.get("pet_revision_id"):
            self._mark_pet_observation_verified(str(rev["pet_revision_id"]), principal.actor_id)
        return {"review": review, "revision": self._store.get_revision(tenant_id=principal.tenant_id, revision_id=revision_id)}

    def timeline_entries_for_clinician(
        self, principal: MedxWorkflowPrincipal, *, patient_id: str
    ) -> list[dict[str, Any]]:
        if not principal.allows_patient(patient_id):
            return []
        rows = self._store.list_for_patient(tenant_id=principal.tenant_id, patient_id=patient_id)
        out: list[dict[str, Any]] = []
        for row in rows:
            out.append(
                {
                    "entry_kind": "patient_companion_contribution",
                    "contribution_id": row["contribution_id"],
                    "revision_id": row["revision_id"],
                    "contribution_type": row["contribution_type"],
                    "occurred_at": row["occurred_at"],
                    "submitted_at": row["submitted_at"],
                    "submission_status": row["submission_status"],
                    "review_status": row["review_status"],
                    "evidence_role": EVIDENCE_ROLE_DEVICE_MEASUREMENT
                    if row["contribution_type"] == CONTRIBUTION_HOME_MEASUREMENT
                    else EVIDENCE_ROLE_PATIENT_SUBMISSION,
                    "patient_reported": True,
                    "visibility": "clinician_full",
                    "summary": self._summary(row),
                }
            )
        return out

    def _summary(self, row: dict[str, Any]) -> str:
        payload = row.get("payload") or {}
        if row["contribution_type"] == CONTRIBUTION_SYMPTOM_DIARY:
            return f"Symptom {payload.get('symptom_label')} severity {payload.get('severity')}"
        if row["contribution_type"] == CONTRIBUTION_HOME_MEASUREMENT:
            return f"Home measure {payload.get('value')} {payload.get('unit')}"
        return f"Correction: {payload.get('correction_text', '')[:80]}"

    def _clinician_view_item(self, principal: MedxWorkflowPrincipal, item: dict[str, Any]) -> dict[str, Any]:
        enriched = dict(item)
        enriched["reviews"] = self._store.reviews_for_revision(revision_id=item["revision_id"])
        if item.get("pet_revision_id"):
            evidence = self._pet_evidence_dict(principal, str(item["pet_revision_id"]))
            enriched["pet_evidence"] = evidence
        return enriched

    def _pet_evidence_dict(self, principal: MedxWorkflowPrincipal, revision_id: str) -> dict[str, Any]:
        migrate_pet_schema()
        store = get_pet_baseline_store()
        patient_row = self._store.connection().execute(
            "SELECT DISTINCT patient_id FROM patient_contribution_revision WHERE pet_revision_id=?;",
            (revision_id,),
        ).fetchone()
        pid = str(patient_row["patient_id"]) if patient_row else ""
        for obs in store.list_observations(patient_id=pid):
            if obs.revision_id == revision_id:
                if not principal.allows_source(obs.source_id):
                    return {"access": "denied", "reason": "source_grant_revoked"}
                d = obs.to_evidence_dict()
                d["evidence_role"] = obs.meta.get("evidence_role")
                d["patient_reported"] = obs.meta.get("patient_reported", False)
                d["clinician_verified"] = obs.meta.get("clinician_verified", False)
                return d
        return {"access": "missing"}

    def _intake_home_measurement(
        self,
        *,
        binding: VerifiedPatientBinding,
        req: ContributionSubmitRequest,
        body: dict[str, Any],
        observation_key_suffix: Optional[str] = None,
        predecessor_revision_id: Optional[str] = None,
    ) -> tuple[Optional[str], list[str]]:
        errors: list[str] = []
        try:
            value = Decimal(str(body["value"]))
        except Exception:
            errors.append("invalid_numeric_value")
            return None, errors
        unit = str(body.get("unit") or "")
        if unit not in {"%", "mmol/mol"}:
            errors.append(f"unit_mismatch:{unit}")

        submitted_at = datetime.now(timezone.utc).isoformat()
        obs_key = f"patient-home-{observation_key_suffix or req.client_request_id[:12]}"
        revision_id = f"pet-patient-{uuid.uuid4().hex[:16]}"
        role = (
            EVIDENCE_ROLE_DEVICE_MEASUREMENT
            if (body.get("device_label") or body.get("stated_source") == "home_glucometer")
            else EVIDENCE_ROLE_PATIENT_SUBMISSION
        )
        obs = VersionedNumericObservation(
            revision_id=revision_id,
            observation_key=obs_key,
            patient_id=binding.patient_id,
            source_id=SOURCE_PATIENT_COMPANION,
            source_revision_number=1 if predecessor_revision_id is None else 2,
            loinc_code=str(body.get("loinc_code") or "4548-4"),
            display="Patient-reported HbA1c (synthetic)",
            value=value,
            unit=unit,
            method_code="patient-reported",
            device_id=str(body.get("device_label") or "patient-device"),
            effective_at=req.occurred_at,
            received_at=submitted_at,
            lifecycle=ObservationLifecycle.CORRECTED if predecessor_revision_id else ObservationLifecycle.FINAL,
            predecessor_revision_id=predecessor_revision_id,
            meta={
                "evidence_role": role,
                "patient_reported": True,
                "clinician_verified": False,
                "contribution_client_request_id": req.client_request_id,
            },
        )
        migrate_pet_schema()
        get_pet_baseline_store().upsert_observations([obs])
        return revision_id, errors

    def _discrepancies_for_revision(
        self, binding: VerifiedPatientBinding, revision: dict[str, Any]
    ) -> list[DiscrepancyNote]:
        if revision["contribution_type"] != CONTRIBUTION_HOME_MEASUREMENT:
            return []
        payload = revision.get("payload") or {}
        migrate_pet_schema()
        store = get_pet_baseline_store()
        notes: list[DiscrepancyNote] = []
        for obs in store.list_observations(patient_id=binding.patient_id):
            if obs.source_id == SOURCE_PATIENT_COMPANION:
                continue
            if obs.loinc_code != str(payload.get("loinc_code") or "4548-4"):
                continue
            if obs.meta.get("evidence_role") == EVIDENCE_ROLE_PATIENT_SUBMISSION:
                continue
            # Same calendar month heuristic for synthetic disagreement demo.
            if obs.effective_at[:7] != str(revision.get("occurred_at") or "")[:7]:
                continue
            if str(obs.value) != str(payload.get("value")) or obs.unit != payload.get("unit"):
                notes.append(
                    DiscrepancyNote(
                        observation_key=obs.observation_key,
                        patient_value=str(payload.get("value")),
                        patient_unit=str(payload.get("unit")),
                        clinic_value=str(obs.value),
                        clinic_unit=obs.unit,
                        message="patient_clinic_value_mismatch",
                    )
                )
        return notes

    def _mark_pet_observation_verified(self, revision_id: str, clinician_actor_id: str) -> None:
        import json

        migrate_pet_schema()
        store = get_pet_baseline_store()
        row = store.conn.execute(
            "SELECT payload_json FROM pet_observation_revision WHERE revision_id=?;",
            (revision_id,),
        ).fetchone()
        if not row:
            return
        meta = json.loads(str(row["payload_json"] or "{}"))
        meta["clinician_verified"] = True
        meta["verified_by"] = clinician_actor_id
        meta["evidence_role_review"] = "reviewer_interpretation"
        store.conn.execute(
            "UPDATE pet_observation_revision SET payload_json=? WHERE revision_id=?;",
            (json.dumps(meta, ensure_ascii=True), revision_id),
        )
        store.conn.commit()

    @staticmethod
    def _patient_mismatch(binding: VerifiedPatientBinding, row: dict[str, Any]) -> bool:
        return str(row.get("patient_id")) != binding.patient_id


@lru_cache(maxsize=1)
def get_patient_companion_service() -> PatientCompanionService:
    return PatientCompanionService()