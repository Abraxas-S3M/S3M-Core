"""Encounter binding via Patient Evidence Twin — no duplicate encounter registry."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from src.medical.care_episode.models import AssociationState
from src.medical.pet.principal import MedxPrincipal
from src.medical.pet.service import PatientEvidenceService
from src.medical.pet.store import ClinicalTime


@dataclass(frozen=True)
class EncounterBindingResult:
    upstream_id: str
    encounter_ref_present: bool
    association_state: AssociationState
    revision_id: Optional[str]
    commit_seq: Optional[int]
    encounter_status: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "upstream_id": self.upstream_id,
            "encounter_ref_present": self.encounter_ref_present,
            "association_state": self.association_state.value,
            "revision_id": self.revision_id,
            "commit_seq": self.commit_seq,
            "encounter_status": self.encounter_status,
        }


def _encounter_from_bundle(bundle: Dict[str, Any], encounter_id: str) -> Optional[Dict[str, Any]]:
    for entry in bundle.get("entry") or []:
        res = (entry or {}).get("resource") or {}
        if res.get("resourceType") == "Encounter" and str(res.get("id") or "") == encounter_id:
            return res
    return None


def _report_encounter_reference(bundle: Dict[str, Any], report_id: str) -> Optional[str]:
    report: Optional[Dict[str, Any]] = None
    for entry in bundle.get("entry") or []:
        res = (entry or {}).get("resource") or {}
        if res.get("resourceType") == "DiagnosticReport" and str(res.get("id") or "") == report_id:
            report = res
            break
    if not report:
        return None
    enc = report.get("encounter")
    if isinstance(enc, dict):
        ref = str(enc.get("reference") or "")
        if ref:
            return ref.split("/")[-1]
    ctx = report.get("context") or {}
    if isinstance(ctx, dict):
        enc_list = ctx.get("encounter") or []
        if enc_list and isinstance(enc_list[0], dict):
            ref = str(enc_list[0].get("reference") or "")
            if ref:
                return ref.split("/")[-1]
    return None


def bind_encounter_from_bundle(
    evidence: PatientEvidenceService,
    principal: MedxPrincipal,
    *,
    patient_id: str,
    source_namespace: str,
    bundle: Dict[str, Any],
    encounter_upstream_id: str,
) -> EncounterBindingResult:
    """Commit Encounter resource into PET; returns binding metadata for episode links."""
    enc = _encounter_from_bundle(bundle, encounter_upstream_id)
    ref_on_report = _report_encounter_reference(bundle, "rad-demo-06")
    ref_present = ref_on_report is not None

    if enc is None:
        return EncounterBindingResult(
            upstream_id=encounter_upstream_id,
            encounter_ref_present=ref_present,
            association_state=AssociationState.MISSING_ENCOUNTER_ID,
            revision_id=None,
            commit_seq=None,
        )

    meta = enc.get("meta") or {}
    version = str(meta.get("versionId") or "1")
    intake = evidence.intake(
        principal,
        patient_id=patient_id,
        source_namespace=source_namespace,
        resource_type="Encounter",
        upstream_id=encounter_upstream_id,
        payload={
            "resource_type": "Encounter",
            "status": str(enc.get("status") or "unknown"),
            "class": enc.get("class"),
            "period": enc.get("period"),
            "synthetic": True,
        },
        upstream_version=version,
        clinical_time=ClinicalTime(
            str((enc.get("period") or {}).get("start") or "2026-02-18"),
            "date",
            False,
        ),
    )
    state = AssociationState.CONFIRMED
    if not ref_present:
        state = AssociationState.UNCERTAIN

    return EncounterBindingResult(
        upstream_id=encounter_upstream_id,
        encounter_ref_present=ref_present,
        association_state=state,
        revision_id=str(intake.revision_id) if intake.revision_id else None,
        commit_seq=intake.commit_seq,
        encounter_status=str(enc.get("status") or "unknown"),
    )


def resolve_association_for_report(
    bundle: Dict[str, Any],
    *,
    report_upstream_id: str,
    expected_encounter_id: Optional[str],
) -> Tuple[AssociationState, Optional[str]]:
    """Classify report–encounter association for reviewer workflow without PET writes."""
    ref = _report_encounter_reference(bundle, report_upstream_id)
    if ref is None:
        return AssociationState.MISSING_ENCOUNTER_ID, None
    if expected_encounter_id and ref != expected_encounter_id:
        return AssociationState.UNCERTAIN, ref
    return AssociationState.CONFIRMED, ref