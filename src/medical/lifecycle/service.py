"""Lifecycle service facade — inventory, retention, legal hold, erasure, export labels."""

from __future__ import annotations

from functools import lru_cache
from typing import Any, Dict, List

from src.medical.lifecycle.erasure import ErasureWorkflowService
from src.medical.lifecycle.export_labels import (
    apply_export_labels,
    consent_allows_export,
    labels_from_categories,
)
from src.medical.lifecycle.inventory import load_data_inventory, validate_inventory_complete
from src.medical.lifecycle.legal_hold import LegalHoldService
from src.medical.lifecycle.retention import PurgeCandidate, RetentionEngine
from src.medical.workflow.principal import MedxWorkflowPrincipal


class LifecycleService:
    """Synthetic data lifecycle operations for compliance rehearsals."""

    def __init__(self) -> None:
        self._holds = LegalHoldService()
        self._retention = RetentionEngine(hold_service=self._holds)
        self._erasure = ErasureWorkflowService(hold_service=self._holds, retention=self._retention)

    def inventory_status(self) -> Dict[str, Any]:
        inv = load_data_inventory()
        gaps = validate_inventory_complete(inv)
        return {
            "store_count": len(inv.stores),
            "complete": not gaps,
            "gaps": gaps,
            "draft_notice": "DRAFT — clinician review required",
        }

    def retention_dry_run(
        self,
        store_id: str,
        candidates: List[PurgeCandidate],
    ) -> Dict[str, Any]:
        report = self._retention.run_purge(store_id, candidates, dry_run=True)
        return report.to_dict()

    def place_legal_hold(self, **kwargs: Any) -> Dict[str, Any]:
        record = self._holds.place_hold(**kwargs)
        return record.__dict__

    def release_legal_hold(self, hold_id: str, **kwargs: Any) -> Dict[str, Any]:
        record = self._holds.release_hold(hold_id, **kwargs)
        return record.__dict__

    def submit_erasure(self, **kwargs: Any) -> Dict[str, Any]:
        req = self._erasure.submit_request(**kwargs)
        return req.__dict__

    def resolve_erasure(self, request_id: str) -> Dict[str, Any]:
        req = self._erasure.resolve_request(request_id)
        return req.__dict__

    def export_resource_with_labels(
        self,
        resource: Dict[str, Any],
        *,
        principal: MedxWorkflowPrincipal,
        patient_ref: str,
        categories: List[str],
    ) -> Dict[str, Any]:
        ctx = labels_from_categories(categories)
        if not consent_allows_export(principal=principal, patient_ref=patient_ref, categories=categories):
            raise PermissionError("consent_denied_for_export")
        return apply_export_labels(resource, ctx)


@lru_cache(maxsize=1)
def get_lifecycle_service() -> LifecycleService:
    return LifecycleService()
