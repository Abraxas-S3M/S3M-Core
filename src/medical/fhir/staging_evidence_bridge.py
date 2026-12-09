"""Bridge committed FHIR bundle intake into PET evidence intake — synthetic rehearsal only."""

from __future__ import annotations

import hashlib
from typing import Any, Dict, Mapping, Optional

from src.medical.fhir.intake import ImportResult, source_namespace_for
from src.medical.fhir.staging_config import load_fhir_staging_local_config, staging_profile_block
from src.medical.pet.principal import MedxPrincipal
from src.medical.pet.service import PatientEvidenceService
from src.medical.pet.store import ClinicalTime


def _diagnostic_report_from_bundle(bundle: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    for entry in bundle.get("entry") or []:
        res = (entry or {}).get("resource") or {}
        if isinstance(res, dict) and res.get("resourceType") == "DiagnosticReport":
            return res
    return None


def evidence_bridge_enabled() -> bool:
    block = load_fhir_staging_local_config().get("evidence_bridge") or {}
    return bool(isinstance(block, dict) and block.get("enabled"))


def build_staging_evidence_principal() -> MedxPrincipal:
    profile = staging_profile_block()
    tenant = str(profile.get("synthetic_tenant_id") or "tenant-medx-local-pilot")
    grants = profile.get("patient_grants") or ["*"]
    allowed = frozenset(str(g) for g in grants)
    return MedxPrincipal(
        tenant_id=tenant,
        actor_id="medx_fhir_staging_connector",
        allowed_patient_ids=allowed,
        role="staging_connector",
    )


def feed_evidence_intake(
    *,
    envelope: Mapping[str, Any],
    import_result: ImportResult,
    evidence_service: PatientEvidenceService,
) -> Dict[str, Any]:
    """Map a committed radiology bundle to PET DiagnosticReport intake without logging PHI."""
    if import_result.status != "committed":
        return {"skipped": True, "reason": "import_not_committed"}
    if not evidence_bridge_enabled():
        return {"skipped": True, "reason": "evidence_bridge_disabled"}
    bundle = envelope.get("bundle") or {}
    if not isinstance(bundle, dict):
        return {"skipped": True, "reason": "missing_bundle"}
    report = _diagnostic_report_from_bundle(bundle) or {}
    patient_id = str(envelope.get("patient_binding_id") or "")
    upstream_id = str(report.get("id") or "")
    if not patient_id or not upstream_id:
        return {"skipped": True, "reason": "missing_binding"}
    principal = build_staging_evidence_principal()
    meta = report.get("meta") or {}
    version = str(meta.get("versionId") or "1")
    predecessor = envelope.get("predecessor")
    predecessor_version = None
    if isinstance(predecessor, dict):
        predecessor_version = str(predecessor.get("immutable_revision") or "").split("/_history/")[-1]
        if predecessor_version and not predecessor_version.isdigit():
            predecessor_version = None
    conclusion = str(report.get("conclusion") or "")
    body = f"CONCLUSION:\n{conclusion}"
    source_adapter = str(envelope.get("source_adapter_id") or "")
    outcome = evidence_service.intake(
        principal,
        patient_id=patient_id,
        source_namespace=source_namespace_for(source_adapter),
        resource_type="DiagnosticReport",
        upstream_id=upstream_id,
        payload={
            "resource_type": "DiagnosticReport",
            "synthetic": True,
            "body": body,
            "conclusion": conclusion,
            "upstream_id": upstream_id,
            "staging_intake_key": import_result.intake_key,
        },
        upstream_version=version,
        clinical_time=ClinicalTime(
            str(report.get("effectiveDateTime") or "2026-01-01"),
            "date",
            False,
        ),
        predecessor_upstream_version=predecessor_version,
        amended=bool(predecessor),
    )
    # Avoid echoing clinical text in returned bridge diagnostics.
    digest = hashlib.sha256(import_result.intake_key.encode()).hexdigest()[:12]
    return {
        "outcome": outcome.outcome,
        "revision_id": str(outcome.revision_id) if outcome.revision_id else None,
        "staging_ref": digest,
    }