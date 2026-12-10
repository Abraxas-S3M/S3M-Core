"""Read-only MEDX FHIR staging preflight — contract vs advertised vs fixture-verified capabilities."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Set

from src.medical.fhir.fixture_service import FixtureServiceError, LocalFixtureFhirService
from src.medical.fhir.site_integration_contract import (
    SiteIntegrationContract,
    compare_contract_versions,
    contract_resource_types,
    resolve_contract_from_staging_config,
)
from src.medical.fhir.staging_checkpoint import MedxFhirStagingCheckpointStore
from src.medical.fhir.store import content_digest


@dataclass
class CapabilityFinding:
    capability_id: str
    category: str  # required | optional | unsupported | unverified
    source: str  # contract | advertised | verified
    detail: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "capability_id": self.capability_id,
            "category": self.category,
            "source": self.source,
            "detail": self.detail,
        }


@dataclass
class StagingPreflightResult:
    site_id: str
    configured_contract_version: str
    status: str
    advertised_capability_ids: List[str] = field(default_factory=list)
    verified_capability_ids: List[str] = field(default_factory=list)
    findings: List[CapabilityFinding] = field(default_factory=list)
    blocked_operations: List[str] = field(default_factory=list)
    remediation: List[str] = field(default_factory=list)
    contract_review_changes: List[str] = field(default_factory=list)
    fixture_exchange_digest: str = ""
    conformance_digest: str = ""
    representative_read_page_id: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "site_id": self.site_id,
            "configured_contract_version": self.configured_contract_version,
            "status": self.status,
            "advertised_capability_ids": list(self.advertised_capability_ids),
            "verified_capability_ids": list(self.verified_capability_ids),
            "findings": [f.to_dict() for f in self.findings],
            "blocked_operations": list(self.blocked_operations),
            "remediation": list(self.remediation),
            "contract_review_changes": list(self.contract_review_changes),
            "fixture_exchange_digest": self.fixture_exchange_digest,
            "conformance_digest": self.conformance_digest,
            "representative_read_page_id": self.representative_read_page_id,
        }


class StagingPreflightError(RuntimeError):
    def __init__(self, code: str, *, remediation: Optional[List[str]] = None) -> None:
        super().__init__(code)
        self.code = code
        self.remediation = list(remediation or [])


def _advertised_ids(capability_statement: Optional[Mapping[str, Any]]) -> Set[str]:
    if not capability_statement:
        return set()
    ids: Set[str] = set()
    for item in capability_statement.get("advertised_capabilities") or []:
        if isinstance(item, dict) and item.get("id"):
            ids.add(str(item["id"]))
    return ids


def _advertised_detail(capability_statement: Optional[Mapping[str, Any]], cap_id: str) -> str:
    if not capability_statement:
        return ""
    for item in capability_statement.get("advertised_capabilities") or []:
        if isinstance(item, dict) and str(item.get("id")) == cap_id:
            return str(item.get("detail") or "")
    return ""


def _verify_from_fixture_read(
    contract: SiteIntegrationContract,
    page_body: Mapping[str, Any],
    *,
    authorized_types: Set[str],
) -> Set[str]:
    """Behaviors evidenced by a successful authorized fixture page read (not server metadata alone)."""
    verified: Set[str] = set()
    trusted = str(page_body.get("trusted_source_id") or "")
    if trusted == contract.source_id:
        verified.add("source.identity")
    envelope = page_body.get("envelope") or {}
    if isinstance(envelope, dict):
        missing_meta = [f for f in contract.required_envelope_metadata if not str(envelope.get(f) or "").strip()]
        if not missing_meta:
            verified.add("metadata.envelope_required_fields")
        bundle = envelope.get("bundle") or {}
        if isinstance(bundle, dict):
            for entry in bundle.get("entry") or []:
                res = (entry or {}).get("resource") or {}
                if not isinstance(res, dict):
                    continue
                rt = str(res.get("resourceType") or "")
                if rt in authorized_types:
                    verified.add(f"interaction.read.{rt}")
                meta = res.get("meta") or {}
                if isinstance(meta, dict) and meta.get("versionId"):
                    verified.add("revision.meta.versionId")
    cursor_param = contract.pagination_cursor_param
    if "next_cursor" in page_body or page_body.get("next_cursor") is None:
        if contract.pagination_style == "cursor_opaque":
            verified.add("pagination.cursor_opaque")
    if str(page_body.get("page_id") or ""):
        verified.add("fixture.page_delivery")
    _ = cursor_param
    return verified


def run_staging_preflight(
    *,
    config: Mapping[str, Any],
    fixture_service: LocalFixtureFhirService,
    checkpoint_store: Optional[MedxFhirStagingCheckpointStore] = None,
    authorization_header: Optional[str] = None,
    persist: bool = True,
) -> StagingPreflightResult:
    """Retrieve capability metadata, compare to contract, exercise one authorized fixture read."""
    contract = resolve_contract_from_staging_config(config)
    cap_stmt = fixture_service.catalog.capability_statement
    advertised = _advertised_ids(cap_stmt)
    if cap_stmt and str(cap_stmt.get("fhirVersion") or "") == contract.fhir_version:
        advertised.add("fhir.version")
    elif _advertised_detail(cap_stmt, "fhir.version") == contract.fhir_version:
        advertised.add("fhir.version")

    findings: List[CapabilityFinding] = []
    contract_levels = contract.capability_ids_from_contract()
    auth = authorization_header or f"Bearer {fixture_service.bearer_token}"

    prior_record: Optional[Dict[str, Any]] = None
    if checkpoint_store is not None:
        prior_record = checkpoint_store.get_site_conformance(contract.site_id)

    fixture_body: Dict[str, Any] = {}
    representative_page_id = ""
    fixture_digest = ""
    verify_exc: Optional[FixtureServiceError] = None

    verify_spec = contract.fixture_verification.get("authorized_read") or {}
    try:
        if verify_spec.get("page_id"):
            representative_page_id = str(verify_spec["page_id"])
            fixture_body = fixture_service.replay_page(representative_page_id, authorization_header=auth)
        else:
            cursor = verify_spec.get("cursor")
            cursor_str = str(cursor) if cursor not in (None, "null") else None
            fixture_body = fixture_service.fetch_page(cursor=cursor_str, authorization_header=auth)
            representative_page_id = str(fixture_body.get("page_id") or "")
        fixture_digest = content_digest(
            {
                "page_id": fixture_body.get("page_id"),
                "trusted_source_id": fixture_body.get("trusted_source_id"),
                "next_cursor": fixture_body.get("next_cursor"),
                "envelope_keys": sorted((fixture_body.get("envelope") or {}).keys())
                if isinstance(fixture_body.get("envelope"), dict)
                else [],
            }
        )
    except FixtureServiceError as exc:
        verify_exc = exc

    authorized_types = contract_resource_types(contract)
    verified: Set[str] = set()
    if fixture_body and not verify_exc:
        verified = _verify_from_fixture_read(contract, fixture_body, authorized_types=authorized_types)
        if str((cap_stmt or {}).get("fhirVersion") or "") == contract.fhir_version:
            verified.add("fhir.version")

    for cap_id, requirement in sorted(contract_levels.items()):
        in_advertised = cap_id in advertised
        in_verified = cap_id in verified
        if requirement == "required":
            if in_verified:
                findings.append(CapabilityFinding(cap_id, "required", "verified", "fixture exchange"))
            elif in_advertised:
                findings.append(
                    CapabilityFinding(cap_id, "unverified", "advertised", "advertised but not evidenced in fixture read")
                )
            else:
                findings.append(CapabilityFinding(cap_id, "required", "contract", "missing from server advertisement"))
        else:
            if in_verified:
                findings.append(CapabilityFinding(cap_id, "optional", "verified", ""))
            elif in_advertised:
                findings.append(CapabilityFinding(cap_id, "optional", "advertised", ""))
            else:
                findings.append(CapabilityFinding(cap_id, "unsupported", "contract", "optional and not advertised"))

    for cap_id in sorted(advertised - set(contract_levels.keys())):
        if cap_id not in verified:
            findings.append(CapabilityFinding(cap_id, "optional", "advertised", "server-only advertisement"))

    blocked: List[str] = []
    remediation: List[str] = []
    required_caps = {k for k, v in contract_levels.items() if v == "required"}
    unmet_required = sorted(required_caps - verified)
    if verify_exc:
        remediation.append(
            f"Fix fixture read failure ({verify_exc.code}); confirm bearer token and catalog page "
            f"{representative_page_id or verify_spec.get('page_id') or 'first page'}."
        )
        blocked.append("paginated_sync")
        blocked.append("overlap_observation_intake")

    for operation, required_caps in _operation_requirements(contract).items():
        missing = [c for c in required_caps if c not in verified]
        if missing:
            blocked.append(operation)
            remediation.append(
                f"Operation {operation} blocked until verified: {', '.join(missing)}. "
                "Update site contract or restore hospital capability."
            )

    review_changes = compare_contract_versions(
        prior_record,
        contract,
        advertised_capability_ids=advertised,
    )
    if prior_record and str(prior_record.get("configured_contract_version") or "") != contract.contract_version:
        review_changes.append(
            f"contract_version_changed:{prior_record.get('configured_contract_version')}->{contract.contract_version}"
        )

    status = "passed"
    if verify_exc or unmet_required:
        status = "failed"
        for cap in unmet_required:
            remediation.append(f"Required capability not verified: {cap}.")
    conformance_payload = {
        "configured_contract_version": contract.contract_version,
        "status": status,
        "advertised_capability_ids": sorted(advertised),
        "verified_capability_ids": sorted(verified),
        "verified_pagination_style": contract.pagination_style,
        "fhir_version": contract.fhir_version,
        "findings": [f.to_dict() for f in findings],
        "blocked_operations": sorted(set(blocked)),
        "remediation": remediation,
        "contract_review_changes": review_changes,
        "fixture_exchange_digest": fixture_digest,
        "representative_read_page_id": representative_page_id,
    }
    conformance_digest = hashlib.sha256(
        json.dumps(conformance_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()

    result = StagingPreflightResult(
        site_id=contract.site_id,
        configured_contract_version=contract.contract_version,
        status=status,
        advertised_capability_ids=sorted(advertised),
        verified_capability_ids=sorted(verified),
        findings=findings,
        blocked_operations=sorted(set(blocked)),
        remediation=remediation,
        contract_review_changes=review_changes,
        fixture_exchange_digest=fixture_digest,
        conformance_digest=conformance_digest,
        representative_read_page_id=representative_page_id,
    )

    if checkpoint_store is not None and persist:
        verified_version = contract.contract_version if status == "passed" else None
        checkpoint_store.save_site_conformance(
            site_id=contract.site_id,
            configured_contract_version=contract.contract_version,
            conformance=conformance_payload,
            conformance_digest=conformance_digest,
            verified_contract_version=verified_version,
        )
        if review_changes:
            frozen = checkpoint_store.get_connector_state().get("last_cursor")
            checkpoint_store.begin_contract_review(contract.site_id, frozen_cursor=frozen, changes=review_changes)
        elif status == "passed" and not checkpoint_store.contract_review_blocks_sync(contract.site_id):
            checkpoint_store.clear_contract_review(contract.site_id)
    return result


def _operation_requirements(contract: SiteIntegrationContract) -> Dict[str, List[str]]:
    out: Dict[str, List[str]] = {}
    for op in ("paginated_sync", "overlap_observation_intake"):
        out[op] = contract.operation_requires_verified(op)
    return out


def assert_operation_allowed(
    result: StagingPreflightResult,
    operation: str,
) -> None:
    if operation in result.blocked_operations:
        raise StagingPreflightError(
            f"operation_blocked:{operation}",
            remediation=result.remediation,
        )


def staging_intake_receipt_from_preflight(
    result: StagingPreflightResult,
    *,
    conformance_record: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Receipt fragment stored with each intake transaction — contract vs verified evidence."""
    verified_version = ""
    if conformance_record:
        verified_version = str(conformance_record.get("verified_contract_version") or "")
    if not verified_version and result.status == "passed":
        verified_version = result.configured_contract_version
    return {
        "site_id": result.site_id,
        "configured_contract_version": result.configured_contract_version,
        "verified_contract_version": verified_version,
        "conformance_digest": result.conformance_digest,
        "fixture_exchange_digest": result.fixture_exchange_digest,
    }


def run_overlap_observation_workflow(
    *,
    envelope: Mapping[str, Any],
    fixture_service: LocalFixtureFhirService,
    preflight: StagingPreflightResult,
) -> Dict[str, Any]:
    """Synthetic workflow that both hospital sites support: Patient + Observation envelope only."""
    assert_operation_allowed(preflight, "overlap_observation_intake")
    bundle = envelope.get("bundle") or {}
    types = set()
    for entry in bundle.get("entry") or []:
        res = (entry or {}).get("resource") or {}
        if isinstance(res, dict) and res.get("resourceType"):
            types.add(str(res["resourceType"]))
    if types - {"Patient", "Observation"}:
        return {"status": "rejected", "reason": "resource_types_outside_overlap"}
    return {
        "status": "ok",
        "site_id": preflight.site_id,
        "catalog_version": fixture_service.catalog.catalog_version,
        "verified_contract_version": preflight.configured_contract_version
        if preflight.status == "passed"
        else "",
    }