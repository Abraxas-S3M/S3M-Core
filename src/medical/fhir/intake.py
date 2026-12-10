"""FHIR R4 collection Bundle intake — narrow imported-resource contract for MEDX Phase 2."""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, MutableMapping, Optional, Set

from src.medical.config import load_fhir_backend_config
from src.medical.fhir.normalize import (
    normalize_diagnostic_report_projection,
    normalize_observation_projection,
    normalize_patient_projection,
    preserve_original_resource,
)
from src.medical.fhir.references import (
    ReferenceIndex,
    immutable_revision_key,
    resolve_reference,
)
from src.medical.fhir.store import MedxIntakeStore, content_digest, get_intake_store
from src.medical.fhir.validate import (
    INTAKE_OPTIONAL_RESOURCE_TYPES,
    INTAKE_RESOURCE_TYPES,
    validate_bundle_import_envelope,
    validate_intake_bundle_shape,
)
from src.medical.fhir.workflow import build_follow_up_questions, route_import_workflow

INTAKE_ENVELOPE_VERSION = "1"


@dataclass
class ImportResult:
    status: str
    intake_key: str
    patient_binding_id: str
    source_adapter_id: str
    bundle_digest: str
    errors: List[str] = field(default_factory=list)
    quarantine_receipts: List[Dict[str, Any]] = field(default_factory=list)
    workflow: Dict[str, Any] = field(default_factory=dict)
    idempotent_replay: bool = False
    staging_intake_receipt: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status,
            "intake_key": self.intake_key,
            "patient_binding_id": self.patient_binding_id,
            "source_adapter_id": self.source_adapter_id,
            "bundle_digest": self.bundle_digest,
            "errors": list(self.errors),
            "quarantine_receipts": list(self.quarantine_receipts),
            "workflow": dict(self.workflow),
            "idempotent_replay": self.idempotent_replay,
            "staging_intake_receipt": dict(self.staging_intake_receipt),
        }


def intake_config() -> Dict[str, Any]:
    cfg = load_fhir_backend_config()
    block = cfg.get("bundle_intake") or {}
    return block if isinstance(block, dict) else {}


def authorized_source_adapter_ids() -> Set[str]:
    adapters = intake_config().get("authorized_source_adapters") or []
    return {str(a) for a in adapters if a}


def source_namespace_for(adapter_id: str) -> str:
    mapping = intake_config().get("source_namespaces") or {}
    if isinstance(mapping, dict) and adapter_id in mapping:
        return str(mapping[adapter_id])
    return f"urn:medx:intake:{adapter_id}"


def source_scope_prefix(adapter_id: str) -> str:
    return str(intake_config().get("source_scope_prefix") or source_namespace_for(adapter_id))


def import_fhir_bundle_envelope(
    envelope: Mapping[str, Any],
    *,
    store: Optional[MedxIntakeStore] = None,
    simulate_transaction_failure: bool = False,
    staging_intake_receipt: Optional[Mapping[str, Any]] = None,
) -> ImportResult:
    """Import a collection Bundle under the MEDX narrow intake contract."""
    store = store or get_intake_store()
    receipt = dict(staging_intake_receipt) if staging_intake_receipt else {}
    errors = validate_bundle_import_envelope(envelope)
    if errors:
        return ImportResult(
            status="rejected",
            intake_key="",
            patient_binding_id=str(envelope.get("patient_binding_id") or ""),
            source_adapter_id=str(envelope.get("source_adapter_id") or ""),
            bundle_digest="",
            errors=errors,
        )

    source_adapter_id = str(envelope["source_adapter_id"])
    patient_binding_id = str(envelope["patient_binding_id"])
    idempotency_key = str(envelope["import_idempotency_key"])
    bundle = envelope["bundle"]
    bundle_digest = content_digest(bundle if isinstance(bundle, dict) else {})
    intake_key = _intake_key(source_adapter_id, idempotency_key)

    authorized = authorized_source_adapter_ids()
    if source_adapter_id not in authorized:
        return ImportResult(
            status="rejected",
            intake_key=intake_key,
            patient_binding_id=patient_binding_id,
            source_adapter_id=source_adapter_id,
            bundle_digest=bundle_digest,
            errors=["unauthorized_source_adapter"],
        )

    existing = store.get_transaction(intake_key)
    if existing:
        if existing.get("bundle_digest") == bundle_digest and existing.get("status") == "committed":
            snap = store.list_workflow_snapshot(patient_binding_id)
            return ImportResult(
                status="committed",
                intake_key=intake_key,
                patient_binding_id=patient_binding_id,
                source_adapter_id=source_adapter_id,
                bundle_digest=bundle_digest,
                workflow={"snapshot": snap, "idempotent_replay": True},
                idempotent_replay=True,
                staging_intake_receipt=receipt,
            )
        if existing.get("bundle_digest") != bundle_digest:
            return ImportResult(
                status="rejected",
                intake_key=intake_key,
                patient_binding_id=patient_binding_id,
                source_adapter_id=source_adapter_id,
                bundle_digest=bundle_digest,
                errors=["idempotency_key_conflict"],
            )
        if existing.get("status") not in {"failed", "in_progress"}:
            return ImportResult(
                status="rejected",
                intake_key=intake_key,
                patient_binding_id=patient_binding_id,
                source_adapter_id=source_adapter_id,
                bundle_digest=bundle_digest,
                errors=["intake_key_in_use"],
            )
        store.delete_transaction(intake_key)

    shape_errors = validate_intake_bundle_shape(bundle)
    if shape_errors:
        return ImportResult(
            status="rejected",
            intake_key=intake_key,
            patient_binding_id=patient_binding_id,
            source_adapter_id=source_adapter_id,
            bundle_digest=bundle_digest,
            errors=shape_errors,
        )

    entries: List[Mapping[str, Any]] = list(bundle.get("entry") or [])
    dedupe_errors, entries = _dedupe_full_urls(entries)
    if dedupe_errors:
        return ImportResult(
            status="rejected",
            intake_key=intake_key,
            patient_binding_id=patient_binding_id,
            source_adapter_id=source_adapter_id,
            bundle_digest=bundle_digest,
            errors=dedupe_errors,
        )

    unsupported = _unsupported_types(entries)
    if unsupported:
        return ImportResult(
            status="rejected",
            intake_key=intake_key,
            patient_binding_id=patient_binding_id,
            source_adapter_id=source_adapter_id,
            bundle_digest=bundle_digest,
            errors=[f"unsupported_resource_type:{t}" for t in sorted(unsupported)],
        )

    patient = _single_patient(entries)
    if patient is None:
        return ImportResult(
            status="rejected",
            intake_key=intake_key,
            patient_binding_id=patient_binding_id,
            source_adapter_id=source_adapter_id,
            bundle_digest=bundle_digest,
            errors=["exactly_one_patient_required"],
        )

    patient_upstream_id = str(patient.get("id") or "")
    if patient_upstream_id != patient_binding_id:
        return ImportResult(
            status="rejected",
            intake_key=intake_key,
            patient_binding_id=patient_binding_id,
            source_adapter_id=source_adapter_id,
            bundle_digest=bundle_digest,
            errors=["patient_binding_mismatch"],
        )

    predecessor = envelope.get("predecessor")
    predecessor_revision: Optional[str] = None
    if isinstance(predecessor, dict):
        predecessor_revision = str(predecessor.get("immutable_revision") or predecessor.get("binding") or "").strip()
        if not predecessor_revision:
            return ImportResult(
                status="rejected",
                intake_key=intake_key,
                patient_binding_id=patient_binding_id,
                source_adapter_id=source_adapter_id,
                bundle_digest=bundle_digest,
                errors=["invalid_predecessor_metadata"],
            )

    index = ReferenceIndex.build(entries, source_scope_prefix=source_scope_prefix(source_adapter_id))
    quarantine: List[Dict[str, Any]] = []
    unresolved_policy = str(intake_config().get("unresolved_reference_policy") or "quarantine_receipt")

    ref_errors: List[str] = []
    for entry in entries:
        res = entry.get("resource") or {}
        if not isinstance(res, dict):
            continue
        rt = str(res.get("resourceType") or "")
        if rt == "Observation" and _observation_value_malformed(res):
            ref_errors.append(f"malformed_observation_value:{res.get('id')}")
        if rt == "DiagnosticReport":
            missing_results = _unresolved_result_refs(res, index)
            if missing_results:
                if unresolved_policy == "reject":
                    ref_errors.append(f"unresolved_diagnostic_report_result:{res.get('id')}")
                else:
                    receipt_id = f"qr-{uuid.uuid4().hex[:16]}"
                    quarantine.append({"receipt_id": receipt_id, "missing_results": missing_results})
    if ref_errors:
        return ImportResult(
            status="rejected",
            intake_key=intake_key,
            patient_binding_id=patient_binding_id,
            source_adapter_id=source_adapter_id,
            bundle_digest=bundle_digest,
            errors=ref_errors,
        )

    tx_payload: Dict[str, Any] = {
        "envelope_version": envelope.get("medx_intake_envelope"),
        "bundle_type": bundle.get("type"),
    }
    if staging_intake_receipt:
        tx_payload["staging_intake_receipt"] = dict(staging_intake_receipt)
    store.begin_transaction(
        intake_key=intake_key,
        source_adapter_id=source_adapter_id,
        patient_binding_id=patient_binding_id,
        bundle_digest=bundle_digest,
        payload=tx_payload,
    )

    if simulate_transaction_failure:
        store.complete_transaction(intake_key, status="failed", error_code="simulated_transaction_failure")
        return ImportResult(
            status="failed",
            intake_key=intake_key,
            patient_binding_id=patient_binding_id,
            source_adapter_id=source_adapter_id,
            bundle_digest=bundle_digest,
            errors=["transaction_failed"],
        )

    try:
        workflow_out: Dict[str, Any] = {}
        source_ns = source_namespace_for(source_adapter_id)

        _store_resource(
            store,
            resource=patient,
            index=index,
            source_ns=source_ns,
            source_adapter_id=source_adapter_id,
            patient_binding_id=patient_binding_id,
            intake_key=intake_key,
            predecessor_revision_key=None,
        )

        for entry in entries:
            res = entry.get("resource") or {}
            if not isinstance(res, dict):
                continue
            rt = str(res.get("resourceType") or "")
            if rt == "Patient":
                continue
            pred = predecessor_revision if rt == "DiagnosticReport" else None
            proj = _store_resource(
                store,
                resource=res,
                index=index,
                source_ns=source_ns,
                source_adapter_id=source_adapter_id,
                patient_binding_id=patient_binding_id,
                intake_key=intake_key,
                predecessor_revision_key=pred,
            )
            _apply_terminology_mapping_if_enabled(
                resource=res,
                source_adapter_id=source_adapter_id,
                patient_binding_id=patient_binding_id,
                intake_key=intake_key,
            )
            if rt == "DiagnosticReport" and isinstance(proj, dict):
                workflow_out = route_import_workflow(
                    store,
                    patient_binding_id=patient_binding_id,
                    intake_key=intake_key,
                    diagnostic_report=res,
                    report_projection=proj,
                    predecessor_revision_key=pred,
                )
                obligation_status = workflow_out.get("obligation_status", "")
                workflow_out["follow_up_questions"] = build_follow_up_questions(
                    patient_binding_id, str(obligation_status)
                )

        for q in quarantine:
            store.add_quarantine_receipt(
                receipt_id=str(q["receipt_id"]),
                intake_key=intake_key,
                reason="unresolved_diagnostic_report_result",
                detail=q,
            )

        store.complete_transaction(intake_key, status="committed")
        snap = store.list_workflow_snapshot(patient_binding_id)
        workflow_out["snapshot"] = snap

        return ImportResult(
            status="committed",
            intake_key=intake_key,
            patient_binding_id=patient_binding_id,
            source_adapter_id=source_adapter_id,
            bundle_digest=bundle_digest,
            quarantine_receipts=quarantine,
            workflow=workflow_out,
            staging_intake_receipt=receipt,
        )
    except Exception:
        store.complete_transaction(intake_key, status="failed", error_code="commit_exception")
        raise


def load_fixture_envelope(fixture_path: str) -> Dict[str, Any]:
    from pathlib import Path

    data = json.loads(Path(fixture_path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("fixture must be object")
    return data


def _intake_key(source_adapter_id: str, idempotency_key: str) -> str:
    raw = f"{source_adapter_id}|{idempotency_key}"
    return hashlib.sha256(raw.encode()).hexdigest()


def _single_patient(entries: List[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    patients = []
    for entry in entries:
        res = entry.get("resource") or {}
        if isinstance(res, dict) and res.get("resourceType") == "Patient":
            patients.append(res)
    if len(patients) != 1:
        return None
    return patients[0]


def _unsupported_types(entries: List[Mapping[str, Any]]) -> Set[str]:
    allowed = set(INTAKE_RESOURCE_TYPES) | set(INTAKE_OPTIONAL_RESOURCE_TYPES)
    found: Set[str] = set()
    for entry in entries:
        res = entry.get("resource") or {}
        if isinstance(res, dict):
            rt = str(res.get("resourceType") or "")
            if rt:
                found.add(rt)
    return found - allowed


def _dedupe_full_urls(
    entries: List[Mapping[str, Any]],
) -> tuple[List[str], List[Mapping[str, Any]]]:
    seen: Dict[str, str] = {}
    errors: List[str] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        full = str(entry.get("fullUrl") or "")
        if not full:
            continue
        digest = content_digest(entry.get("resource") or {})
        if full in seen and seen[full] != digest:
            errors.append(f"duplicate_fullurl_conflict:{full}")
        seen[full] = digest
    return errors, entries


def _observation_value_malformed(res: Mapping[str, Any]) -> bool:
    qty = res.get("valueQuantity")
    if qty is None:
        return False
    if not isinstance(qty, dict):
        return True
    val = qty.get("value")
    if val is None:
        return False
    try:
        float(val)
        return False
    except (TypeError, ValueError):
        return True


def _unresolved_result_refs(res: Mapping[str, Any], index: ReferenceIndex) -> List[str]:
    missing: List[str] = []
    results = res.get("result") or []
    if not isinstance(results, list):
        return missing
    for ref_obj in results:
        if not isinstance(ref_obj, dict):
            continue
        ref = str(ref_obj.get("reference") or "")
        resolved = resolve_reference(ref, index, allowed_resource_types={"Observation"})
        if resolved is None or resolved.resolution == "inert_external":
            if resolved and resolved.resolution == "inert_external":
                continue
            missing.append(ref or "<empty>")
    return missing


def _apply_terminology_mapping_if_enabled(
    *,
    resource: Mapping[str, Any],
    source_adapter_id: str,
    patient_binding_id: str,
    intake_key: str,
) -> None:
    """Optional site terminology derivation — failures are non-fatal to intake commit."""
    block = intake_config().get("terminology_mapping") or {}
    if not (isinstance(block, dict) and block.get("enabled")):
        return
    try:
        from src.medical.fhir.terminology.service import get_site_terminology_service

        svc = get_site_terminology_service()
        svc.apply_resource(
            resource=dict(resource),
            source_adapter_id=source_adapter_id,
            patient_binding_id=patient_binding_id,
            intake_key=intake_key,
        )
    except Exception:
        return


def _store_resource(
    store: MedxIntakeStore,
    *,
    resource: Mapping[str, Any],
    index: ReferenceIndex,
    source_ns: str,
    source_adapter_id: str,
    patient_binding_id: str,
    intake_key: str,
    predecessor_revision_key: Optional[str],
) -> Dict[str, Any]:
    original = preserve_original_resource(resource)
    rtype = str(resource.get("resourceType") or "")
    rid = str(resource.get("id") or "")
    vid = None
    meta = resource.get("meta") or {}
    if isinstance(meta, dict) and meta.get("versionId") is not None:
        vid = str(meta.get("versionId"))
    rev = immutable_revision_key(rtype, rid, vid)

    subject_field = "subject" if rtype != "Patient" else None
    subject_resolved = None
    if subject_field:
        subj = resource.get(subject_field) or {}
        if isinstance(subj, dict):
            subject_resolved = resolve_reference(
                str(subj.get("reference") or ""),
                index,
                allowed_resource_types={"Patient"},
            )

    projection: Dict[str, Any]
    if rtype == "Patient":
        projection = normalize_patient_projection(resource)
    elif rtype == "Observation":
        projection = normalize_observation_projection(resource, subject_resolved=subject_resolved)
    elif rtype == "DiagnosticReport":
        result_revisions: List[str] = []
        for ref_obj in resource.get("result") or []:
            if isinstance(ref_obj, dict):
                resolved = resolve_reference(
                    str(ref_obj.get("reference") or ""),
                    index,
                    allowed_resource_types={"Observation"},
                )
                if resolved and resolved.resolution != "inert_external":
                    result_revisions.append(resolved.immutable_revision_key)
        projection = normalize_diagnostic_report_projection(
            resource,
            subject_resolved=subject_resolved,
            result_revisions=result_revisions,
        )
    else:
        projection = {"resource_type": rtype, "upstream_id": rid}

    store.put_resource(
        revision_key=rev,
        resource_type=rtype,
        upstream_id=rid,
        version_id=vid,
        source_namespace=source_ns,
        source_adapter_id=source_adapter_id,
        patient_binding_id=patient_binding_id,
        original=original,
        projection=projection,
        intake_key=intake_key,
        predecessor_revision_key=predecessor_revision_key,
    )
    return projection