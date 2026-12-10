"""Bounded read-only MEDX FHIR staging connector — fixture simulator to bundle intake."""

from __future__ import annotations

import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Mapping, Optional

import urllib.error
import urllib.request

from src.medical.fhir.fixture_service import FixtureServiceError, LocalFixtureFhirService
from src.medical.fhir.intake import import_fhir_bundle_envelope
from src.medical.fhir.staging_checkpoint import MedxFhirStagingCheckpointStore, get_staging_checkpoint_store
from src.medical.fhir.staging_config import load_fhir_staging_local_config
from src.medical.fhir.staging_evidence_bridge import feed_evidence_intake
from src.medical.fhir.staging_observability import build_staging_observability_snapshot
from src.medical.fhir.staging_preflight import (
    StagingPreflightError,
    assert_operation_allowed,
    run_staging_preflight,
    staging_intake_receipt_from_preflight,
)
from src.medical.fhir.site_integration_contract import resolve_contract_from_staging_config
from src.medical.fhir.store import MedxIntakeStore, content_digest, get_intake_store
from src.medical.pet.service import PatientEvidenceService, get_patient_evidence_service

LOGGER = logging.getLogger(__name__)


class StagingConnectorDisabledError(RuntimeError):
    pass


class StagingSourceMappingError(RuntimeError):
    pass


@dataclass
class StagingSyncResult:
    run_id: str
    status: str
    pages_committed: int = 0
    pages_failed: int = 0
    pages_skipped: int = 0
    errors: List[str] = field(default_factory=list)
    evidence_bridge: List[Dict[str, Any]] = field(default_factory=list)
    preflight: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "run_id": self.run_id,
            "status": self.status,
            "pages_committed": self.pages_committed,
            "pages_failed": self.pages_failed,
            "pages_skipped": self.pages_skipped,
            "errors": list(self.errors),
            "evidence_bridge": list(self.evidence_bridge),
            "preflight": dict(self.preflight),
        }


class MedxFhirStagingConnector:
    """Pulls paginated synthetic FHIR envelopes and commits through existing intake contract."""

    def __init__(
        self,
        *,
        intake_store: Optional[MedxIntakeStore] = None,
        checkpoint_store: Optional[MedxFhirStagingCheckpointStore] = None,
        fixture_service: Optional[LocalFixtureFhirService] = None,
        evidence_service: Optional[PatientEvidenceService] = None,
        http_fetcher: Optional[Callable[..., Dict[str, Any]]] = None,
        config: Optional[Mapping[str, Any]] = None,
    ) -> None:
        self._config = dict(config or load_fhir_staging_local_config())
        self._intake = intake_store or get_intake_store()
        self._checkpoint = checkpoint_store or get_staging_checkpoint_store()
        self._fixture = fixture_service or LocalFixtureFhirService.from_config(self._config)
        self._evidence = evidence_service or get_patient_evidence_service()
        self._http_fetcher = http_fetcher

    def _connector_enabled_for_config(self) -> bool:
        if str(self._config.get("operational_status") or "").lower() == "disabled":
            return False
        conn = self._config.get("connector") or {}
        return bool(isinstance(conn, dict) and conn.get("enabled"))

    def ensure_startup_allowed(self) -> None:
        if not self._connector_enabled_for_config():
            raise StagingConnectorDisabledError("connector_disabled")
        self._validate_source_mapping()

    def run_preflight(self, *, persist: bool = True) -> Dict[str, Any]:
        """Read-only capability conformance — does not mutate intake."""
        result = run_staging_preflight(
            config=self._config,
            fixture_service=self._fixture,
            checkpoint_store=self._checkpoint if persist else None,
            persist=persist,
        )
        return result.to_dict()

    def observability(self) -> Dict[str, Any]:
        snap = build_staging_observability_snapshot(self._checkpoint)
        try:
            contract = resolve_contract_from_staging_config(self._config)
            conf = self._checkpoint.get_site_conformance(contract.site_id)
            if conf:
                snap["site_conformance"] = {
                    "configured_contract_version": conf.get("configured_contract_version"),
                    "verified_contract_version": conf.get("verified_contract_version"),
                    "conformance_digest": conf.get("conformance_digest"),
                    "contract_review_status": conf.get("contract_review_status"),
                }
        except (ValueError, FileNotFoundError):
            pass
        return snap

    def run_sync(self, *, resume: bool = True, skip_preflight: bool = False) -> StagingSyncResult:
        self.ensure_startup_allowed()
        run_id = uuid.uuid4().hex[:16]
        preflight_result = None
        intake_receipt: Dict[str, Any] = {}
        contract = resolve_contract_from_staging_config(self._config)
        review = self._checkpoint.contract_review_blocks_sync(contract.site_id)
        if review:
            blocked = StagingSyncResult(
                run_id=run_id,
                status="blocked",
                errors=["contract_review_pending", *(review.get("changes") or [])],
            )
            return blocked
        if not skip_preflight:
            preflight_result = run_staging_preflight(
                config=self._config,
                fixture_service=self._fixture,
                checkpoint_store=self._checkpoint,
            )
            review = self._checkpoint.contract_review_blocks_sync(contract.site_id)
            if review:
                blocked = StagingSyncResult(
                    run_id=run_id,
                    status="blocked",
                    errors=["contract_review_pending", *(review.get("changes") or [])],
                    preflight=preflight_result.to_dict(),
                )
                return blocked
            try:
                assert_operation_allowed(preflight_result, "paginated_sync")
            except StagingPreflightError as exc:
                blocked = StagingSyncResult(
                    run_id=run_id,
                    status="blocked",
                    errors=[exc.code, *exc.remediation],
                    preflight=preflight_result.to_dict(),
                )
                return blocked
            conf_record = self._checkpoint.get_site_conformance(contract.site_id)
            intake_receipt = staging_intake_receipt_from_preflight(
                preflight_result,
                conformance_record=conf_record,
            )
        self._checkpoint.begin_run(run_id)
        cursor: Optional[str] = None
        if resume:
            state = self._checkpoint.get_connector_state()
            cursor = state.get("last_cursor")
        result = StagingSyncResult(
            run_id=run_id,
            status="in_progress",
            preflight=preflight_result.to_dict() if preflight_result else {},
        )
        bearer = self._fixture.bearer_token
        auth_header = f"Bearer {bearer}"
        safety_pages = 0
        max_pages = len(self._fixture.catalog.pages) + 5
        try:
            while safety_pages < max_pages:
                safety_pages += 1
                page_body = self._fetch_with_retry(cursor=cursor, auth_header=auth_header)
                page_id = str(page_body.get("page_id") or "")
                if not page_id:
                    result.errors.append("missing_page_id")
                    break
                existing = self._checkpoint.get_page_checkpoint(page_id)
                if existing and existing.status == "committed":
                    result.pages_skipped += 1
                    cursor = page_body.get("next_cursor")
                    if not cursor:
                        break
                    continue
                envelope = page_body.get("envelope") or {}
                trusted = str(page_body.get("trusted_source_id") or "")
                expected_trusted = str((self._config.get("trusted_source") or {}).get("source_id") or "")
                if expected_trusted and trusted != expected_trusted:
                    self._checkpoint.record_page_failure(
                        page_id=page_id,
                        import_idempotency_key=str(envelope.get("import_idempotency_key") or page_id),
                        error_code="trusted_source_mismatch",
                    )
                    result.pages_failed += 1
                    result.errors.append("trusted_source_mismatch")
                    cursor = page_body.get("next_cursor")
                    continue
                mapping_err = self._validate_envelope_source_mapping(envelope)
                if mapping_err:
                    self._checkpoint.record_page_failure(
                        page_id=page_id,
                        import_idempotency_key=str(envelope.get("import_idempotency_key") or page_id),
                        error_code=mapping_err,
                    )
                    result.pages_failed += 1
                    result.errors.append(mapping_err)
                    cursor = page_body.get("next_cursor")
                    continue
                patient_binding = str(envelope.get("patient_binding_id") or "")
                if not self._patient_authorized(patient_binding):
                    self._checkpoint.record_page_failure(
                        page_id=page_id,
                        import_idempotency_key=str(envelope.get("import_idempotency_key") or page_id),
                        error_code="patient_not_granted",
                    )
                    result.pages_failed += 1
                    result.errors.append("patient_not_granted")
                    cursor = page_body.get("next_cursor")
                    continue
                import_result = import_fhir_bundle_envelope(
                    envelope,
                    store=self._intake,
                    staging_intake_receipt=intake_receipt or None,
                )
                idem = str(envelope.get("import_idempotency_key") or "")
                digest = content_digest(envelope.get("bundle") if isinstance(envelope.get("bundle"), dict) else {})
                if import_result.status == "committed":
                    self._checkpoint.record_page_success(
                        page_id=page_id,
                        import_idempotency_key=idem,
                        bundle_digest=digest,
                        intake_key=import_result.intake_key,
                        next_cursor=page_body.get("next_cursor"),
                    )
                    result.pages_committed += 1
                    bridge = feed_evidence_intake(
                        envelope=envelope,
                        import_result=import_result,
                        evidence_service=self._evidence,
                    )
                    result.evidence_bridge.append(bridge)
                elif import_result.status == "failed":
                    self._checkpoint.record_page_failure(
                        page_id=page_id,
                        import_idempotency_key=idem,
                        error_code="intake_transaction_failed",
                    )
                    result.pages_failed += 1
                    result.errors.append("intake_transaction_failed")
                else:
                    code = import_result.errors[0] if import_result.errors else "intake_rejected"
                    self._checkpoint.record_page_failure(
                        page_id=page_id,
                        import_idempotency_key=idem,
                        error_code=code,
                    )
                    result.pages_failed += 1
                    result.errors.append(code)
                cursor = page_body.get("next_cursor")
                if not cursor:
                    break
            result.status = "completed" if result.pages_failed == 0 else "completed_with_failures"
        except FixtureServiceError as exc:
            result.status = "failed"
            result.errors.append(exc.code)
            LOGGER.warning("staging_sync_fixture_error code=%s", exc.code)
        finally:
            self._checkpoint.complete_run(
                run_id,
                status=result.status,
                pages_committed=result.pages_committed,
                pages_failed=result.pages_failed,
                detail={"errors": result.errors, "pages_skipped": result.pages_skipped},
            )
        return result

    def _validate_source_mapping(self) -> None:
        trusted = self._config.get("trusted_source") or {}
        catalog = self._fixture.catalog
        if str(trusted.get("source_id") or "") != catalog.trusted_source_id:
            raise StagingSourceMappingError("trusted_source_catalog_mismatch")
        if str(trusted.get("source_adapter_id") or "") != catalog.source_adapter_id:
            raise StagingSourceMappingError("source_adapter_catalog_mismatch")
        grants = (self._config.get("pilot") or {}).get("source_grants") or []
        adapter = str(trusted.get("source_adapter_id") or "")
        if grants and adapter not in grants:
            raise StagingSourceMappingError("source_adapter_not_granted")

    def _validate_envelope_source_mapping(self, envelope: Mapping[str, Any]) -> Optional[str]:
        expected = str((self._config.get("trusted_source") or {}).get("source_adapter_id") or "")
        actual = str(envelope.get("source_adapter_id") or "")
        if expected and actual != expected:
            return "invalid_source_mapping"
        return None

    def _patient_authorized(self, patient_binding_id: str) -> bool:
        grants = (self._config.get("pilot") or {}).get("patient_grants") or []
        if not grants:
            return True
        for grant in grants:
            g = str(grant)
            if g == patient_binding_id:
                return True
            if g.endswith("*") and patient_binding_id.startswith(g[:-1]):
                return True
        return False

    def _fetch_with_retry(self, *, cursor: Optional[str], auth_header: str) -> Dict[str, Any]:
        conn_cfg = self._config.get("connector") or {}
        retry_cfg = conn_cfg.get("retry") or {}
        timeout_cfg = conn_cfg.get("timeout") or {}
        max_attempts = int(retry_cfg.get("max_attempts") or 3)
        backoff = float(retry_cfg.get("initial_backoff_seconds") or 0.05)
        max_backoff = float(retry_cfg.get("max_backoff_seconds") or 0.5)
        retry_status = set(int(x) for x in (retry_cfg.get("retryable_http_status") or [503]))
        read_timeout = float(timeout_cfg.get("read_seconds") or 5.0)
        last_code = "fetch_failed"
        for attempt in range(max_attempts):
            try:
                if self._http_fetcher is not None:
                    return self._http_fetcher(cursor=cursor, authorization_header=auth_header)
                mode = str((self._config.get("fixture_service") or {}).get("mode") or "local_in_process")
                if mode == "http":
                    return self._http_get_page(cursor=cursor, auth_header=auth_header, read_timeout=read_timeout)
                return self._fixture.fetch_page(cursor=cursor, authorization_header=auth_header)
            except FixtureServiceError as exc:
                last_code = exc.code
                if exc.status in retry_status and attempt + 1 < max_attempts:
                    time.sleep(min(backoff, max_backoff))
                    backoff = min(backoff * 2, max_backoff)
                    continue
                raise
            except urllib.error.HTTPError as exc:
                last_code = f"http_{exc.code}"
                if exc.code in retry_status and attempt + 1 < max_attempts:
                    time.sleep(min(backoff, max_backoff))
                    backoff = min(backoff * 2, max_backoff)
                    continue
                raise FixtureServiceError(last_code, exc.code) from exc
            except urllib.error.URLError:
                last_code = "network_error"
                if attempt + 1 < max_attempts:
                    time.sleep(min(backoff, max_backoff))
                    backoff = min(backoff * 2, max_backoff)
                    continue
                raise FixtureServiceError(last_code, 503)
        raise FixtureServiceError(last_code, 503)

    def _http_get_page(self, *, cursor: Optional[str], auth_header: str, read_timeout: float) -> Dict[str, Any]:
        import json
        from urllib.parse import urlencode

        base = str((self._config.get("fixture_service") or {}).get("base_url") or "")
        qs = urlencode({"_cursor": cursor or ""})
        url = f"{base.rstrip('/')}/fhir/staging/pages?{qs}"
        req = urllib.request.Request(url, headers={"Authorization": auth_header})
        with urllib.request.urlopen(req, timeout=read_timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            if not isinstance(data, dict):
                raise FixtureServiceError("invalid_fixture_response", 502)
            return data