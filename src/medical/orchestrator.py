"""MEDX orchestrator — synthetic Patient 360 and registry views; no weight execution."""

from __future__ import annotations

from functools import lru_cache
from typing import Any, Dict, Optional

from src.medical.acquisition.preflight import run_acquisition_preflight
from src.medical.adapters.registry import adapter_status_map
from src.medical.admission import admission_summary
from src.medical.audit import audit_report
from src.medical.clinical_safety import assert_role_allowed
from src.medical.fhir.backend import fhir_backend_summary
from src.medical.fhir.intake import import_fhir_bundle_envelope
from src.medical.fhir.store import get_intake_store, reset_default_intake_store
from src.medical.integrations.catalog import integration_snapshot
from src.medical.flags import medx_api_enabled, medx_inference_enabled
from src.medical.insights import build_clinician_insights
from src.medical.evidence_twin import get_pet_service
from src.medical.evidence_twin.fixtures import (
    CASE_AMBIGUOUS,
    CASE_VERIFIED,
    FEED_LAB_A,
    FEED_LAB_B,

)
from src.medical.patient360 import build_patient_360
from src.medical.registry import MedxModelRegistry
from src.medical.task_router import MedxSpecialistTaskRequest, MedxTaskRouter, get_medx_task_router
from src.medical.task_router.models import default_policy_version


class MedxOrchestrator:
    """Healthcare domain coordinator isolated from military quad-engine routing."""

    CLINICAL_ROLES = ("clinician", "researcher", "auditor", "medx_demo")
    PET_REVIEW_ROLES = ("clinician", "auditor")

    def __init__(
        self,
        registry: Optional[MedxModelRegistry] = None,
        task_router: Optional[MedxTaskRouter] = None,
    ) -> None:
        self._registry = registry or MedxModelRegistry.from_config()
        self._task_router = task_router or get_medx_task_router()

    def status(self) -> Dict[str, Any]:
        from src.medical.model_gateway.catalog import load_gateway_provider_catalog_cached

        return {
            "domain": "medx",
            "api_enabled": medx_api_enabled(),
            "inference_enabled": medx_inference_enabled(),
            "human_review_required": True,
            "autonomous_treatment_enabled": False,
            "registry": self._registry.summary(),
            "adapters": adapter_status_map(),
            "fhir_backend": fhir_backend_summary(),
            "task_router_policy": default_policy_version(),
            "inference_providers": load_gateway_provider_catalog_cached().summary(),
        }

    def upstream_audits(self) -> Dict[str, Any]:
        return audit_report()

    def integrations(self, *, patient_id: str = "synthetic-demo") -> Dict[str, Any]:
        return integration_snapshot(patient_id=patient_id)

    def model_admission(self) -> Dict[str, Any]:
        return admission_summary(registry=self._registry)

    def preflight(self, *, skip_r2: bool = False) -> Dict[str, Any]:
        return run_acquisition_preflight(registry=self._registry, skip_r2=skip_r2).to_dict()

    def patient_360(self, *, seed: int = 42, role: str = "medx_demo") -> Dict[str, Any]:
        if not assert_role_allowed(role, self.CLINICAL_ROLES):
            return {"error": "role_denied", "role": role, "allowed_roles": list(self.CLINICAL_ROLES)}
        dashboard = build_patient_360(seed=seed)
        dashboard["ai_insights"] = build_clinician_insights(dashboard)
        return dashboard

    def import_fhir_bundle(self, envelope: Dict[str, Any]) -> Dict[str, Any]:
        """Import a checked-in or adapter-supplied FHIR collection Bundle envelope."""
        result = import_fhir_bundle_envelope(envelope, store=get_intake_store())
        return result.to_dict()

    def fhir_staging_observability(self) -> Dict[str, Any]:
        from src.medical.fhir.staging_connector import MedxFhirStagingConnector

        return MedxFhirStagingConnector().observability()

    def fhir_staging_sync(self, *, resume: bool = True) -> Dict[str, Any]:
        from src.medical.fhir.staging_config import apply_pilot_database_env
        from src.medical.fhir.staging_connector import MedxFhirStagingConnector
        from src.medical.fhir.staging_handoff_bridge import handoff_pages_from_staging_checkpoint
        from src.medical.fhir.staging_checkpoint import get_staging_checkpoint_store
        from src.medical.fhir.fixture_service import LocalFixtureFhirService
        from src.medical.synthetic_case.service import SyntheticCaseService

        apply_pilot_database_env()
        connector = MedxFhirStagingConnector()
        sync = connector.run_sync(resume=resume).to_dict()
        fixture = LocalFixtureFhirService.from_config()
        checkpoint = get_staging_checkpoint_store()
        bridge = handoff_pages_from_staging_checkpoint(
            checkpoint, fixture=fixture, case_service=SyntheticCaseService(), process=True
        )
        return {"sync": sync, "handoff_bridge": bridge}

    def fhir_staging_operator_snapshot(self) -> Dict[str, Any]:
        from src.medical.fhir.staging_checkpoint import get_staging_checkpoint_store
        from src.medical.fhir.staging_config import apply_pilot_database_env
        from src.medical.fhir.staging_operator_snapshot import build_operator_site_snapshot

        apply_pilot_database_env()
        return build_operator_site_snapshot(get_staging_checkpoint_store())

    def fhir_staging_process_handoffs(self) -> Dict[str, Any]:
        from src.medical.fhir.staging_config import apply_pilot_database_env
        from src.medical.synthetic_case.service import SyntheticCaseService

        apply_pilot_database_env()
        svc = SyntheticCaseService()
        return svc.process_pending_handoffs()

    def fhir_staging_requeue_handoffs(self, *, consumer: str | None = None) -> Dict[str, Any]:
        from src.medical.fhir.staging_config import apply_pilot_database_env
        from src.medical.synthetic_case.service import SyntheticCaseService

        apply_pilot_database_env()
        svc = SyntheticCaseService()
        count = svc._handoff.requeue_failed(consumer=consumer)
        return {"requeued": count, "pending": svc._handoff.pending_count()}

    def fhir_staging_backup(self, *, label: str = "operator-api") -> Dict[str, Any]:
        from src.medical.fhir.staging_backup import backup_pilot_stores

        return backup_pilot_stores(label=label)

    def fhir_staging_restore(self, *, backup_dir: str) -> Dict[str, Any]:
        from src.medical.fhir.staging_backup import restore_pilot_stores

        from src.medical.fhir.store import clear_intake_store_singleton
        from src.medical.fhir.staging_checkpoint import clear_staging_checkpoint_singleton
        from src.medical.persistence.store import clear_medx_store_singleton
        from src.medical.synthetic_case.service import get_synthetic_case_service

        out = restore_pilot_stores(backup_dir=backup_dir)
        clear_intake_store_singleton()
        clear_staging_checkpoint_singleton()
        clear_medx_store_singleton()
        get_synthetic_case_service.cache_clear()  # type: ignore[attr-defined]
        return out

    def fhir_staging_preflight(self) -> Dict[str, Any]:
        from src.medical.fhir.staging_config import apply_pilot_database_env
        from src.medical.fhir.staging_connector import MedxFhirStagingConnector

        apply_pilot_database_env()
        return MedxFhirStagingConnector().run_preflight()

    def reset_fhir_intake_store(self) -> Dict[str, Any]:
        """Reset in-memory intake database for deterministic demonstrations."""
        reset_default_intake_store()
        return {"reset": True}

    def pet_handoff(self, *, role: str = "clinician") -> Dict[str, Any]:
        if not assert_role_allowed(role, self.CLINICAL_ROLES):
            return {"error": "role_denied", "role": role, "allowed_roles": list(self.CLINICAL_ROLES)}
        return get_pet_service().handoff_examples()

    def pet_deliver_case(
        self, *, case_id: str, role: str = "clinician", feed_b_first: bool = False
    ) -> Dict[str, Any]:
        if not assert_role_allowed(role, self.CLINICAL_ROLES):
            return {"error": "role_denied", "role": role, "allowed_roles": list(self.CLINICAL_ROLES)}
        if case_id not in {CASE_VERIFIED, CASE_AMBIGUOUS}:
            return {"error": "unknown_case", "allowed": [CASE_VERIFIED, CASE_AMBIGUOUS]}
        return get_pet_service().deliver_deterministic_case(case_id, feed_b_first=feed_b_first)

    def pet_timeline(
        self,
        *,
        role: str,
        tenant_id: str,
        internal_patient_id: str,
        granted_feeds: Optional[str] = None,
    ) -> Dict[str, Any]:
        if not assert_role_allowed(role, self.CLINICAL_ROLES):
            return {"error": "role_denied", "role": role, "allowed_roles": list(self.CLINICAL_ROLES)}
        feeds = _parse_feed_scope(granted_feeds)
        return {
            "timeline": get_pet_service().evidence_timeline(
                tenant_id=tenant_id,
                internal_patient_id=internal_patient_id,
                granted_feed_ids=feeds,
            )
        }

    def pet_candidates(
        self,
        *,
        role: str,
        tenant_id: str,
        internal_patient_id: str,
        feed_id: Optional[str] = None,
        granted_feeds: Optional[str] = None,
    ) -> Dict[str, Any]:
        if not assert_role_allowed(role, self.CLINICAL_ROLES):
            return {"error": "role_denied", "role": role, "allowed_roles": list(self.CLINICAL_ROLES)}
        feeds = _parse_feed_scope(granted_feeds)
        return {
            "candidates": get_pet_service().search_candidates(
                tenant_id=tenant_id,
                internal_patient_id=internal_patient_id,
                feed_id=feed_id,
                granted_feed_ids=feeds,
            )
        }

    def pet_review(
        self,
        *,
        action: str,
        relationship_id: str,
        role: str,
        tenant_id: str,
        internal_patient_id: str,
        reviewer_id: str,
        left_version: str,
        right_version: str,
        granted_feeds: Optional[str] = None,
        finding_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        if not assert_role_allowed(role, self.PET_REVIEW_ROLES):
            return {"error": "role_denied", "role": role, "allowed_roles": list(self.PET_REVIEW_ROLES)}
        feeds = _parse_feed_scope(granted_feeds)
        svc = get_pet_service()
        kwargs = {
            "relationship_id": relationship_id,
            "tenant_id": tenant_id,
            "internal_patient_id": internal_patient_id,
            "granted_feed_ids": feeds,
            "reviewer_id": reviewer_id,
            "left_version": left_version,
            "right_version": right_version,
        }
        if action == "confirm":
            return svc.review_confirm(finding_id=finding_id, **kwargs)
        if action == "reject":
            return svc.review_reject(**kwargs)
        if action == "reverse":
            return svc.review_reverse(**kwargs)
        return {"error": "unknown_action", "allowed": ["confirm", "reject", "reverse"]}

    def pet_change_brief(self, *, role: str = "auditor") -> Dict[str, Any]:
        if not assert_role_allowed(role, self.CLINICAL_ROLES):
            return {"error": "role_denied", "role": role, "allowed_roles": list(self.CLINICAL_ROLES)}
        return {"entries": get_pet_service().change_brief()}

    def specialist_task_route(
        self,
        *,
        role: str,
        request_body: Dict[str, Any],
        principal_tenant_id: str,
        source_grants: Optional[set[str]] = None,
    ) -> Dict[str, Any]:
        """Route a bounded MEDX specialist task using trusted snapshots (no model weights)."""
        if not assert_role_allowed(role, self.CLINICAL_ROLES):
            return {"error": "role_denied", "role": role, "allowed_roles": list(self.CLINICAL_ROLES)}
        from src.medical.workflow.capabilities import normalize_capabilities
        from src.medical.workflow.principal import MedxWorkflowPrincipal

        principal = MedxWorkflowPrincipal(
            actor_id=str(request_body.get("actor_id") or role),
            tenant_id=principal_tenant_id,
            capabilities=frozenset(normalize_capabilities(["medx:read", "medx:review"])),
            patient_grants=frozenset({str(request_body.get("patient_id") or "*")}),
            source_grants=frozenset(source_grants or {"*"}),
            auth_source="orchestrator",
        )
        modalities = request_body.get("available_modalities") or []
        request = MedxSpecialistTaskRequest(
            task_id=str(request_body.get("task_id") or ""),
            purpose=str(request_body.get("purpose") or ""),
            authorized_snapshot_id=str(request_body.get("authorized_snapshot_id") or ""),
            available_modalities=frozenset(str(m) for m in modalities),
            policy_version=str(request_body.get("policy_version") or default_policy_version()),
            tenant_id=principal_tenant_id,
            patient_id=str(request_body.get("patient_id") or ""),
            task_params=dict(request_body.get("task_params") or {}),
            preferred_producer_id=request_body.get("preferred_producer_id"),
        )
        return self._task_router.route(request, principal=principal)

    def specialist_run_audit(self, *, role: str, run_id: str) -> Dict[str, Any]:
        if not assert_role_allowed(role, ("auditor", "clinician", "medx_demo")):
            return {"error": "role_denied", "role": role}
        audit = self._task_router.get_run_audit(run_id=run_id)
        if audit is None:
            return {"error": "run_not_found", "run_id": run_id}
        return audit


def _parse_feed_scope(granted_feeds: Optional[str]) -> set[str]:
    if not granted_feeds:
        return {FEED_LAB_A, FEED_LAB_B}
    parts = {p.strip() for p in granted_feeds.split(",") if p.strip()}
    return parts or {FEED_LAB_A, FEED_LAB_B}


@lru_cache(maxsize=1)
def get_medx_orchestrator() -> MedxOrchestrator:
    return MedxOrchestrator()
