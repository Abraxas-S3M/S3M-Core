"""Federated research coordinator — dispatch, idempotency, envelope validation, summaries."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

from src.medical.federated_research.cohort_definitions import CohortRegistry, load_cohort_registry
from src.medical.federated_research.combiner import build_coordinator_summary
from src.medical.federated_research.coordinator_store import FederatedCoordinatorStore
from src.medical.federated_research.models import assert_coordinator_safe_envelope
from src.medical.federated_research.release_policy import FederatedReleasePolicy, load_release_policy

SiteDispatchFn = Callable[..., Dict[str, Any]]


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class FederatedResearchCoordinator:
    def __init__(
        self,
        store: FederatedCoordinatorStore,
        *,
        registry: Optional[CohortRegistry] = None,
        release_policy: Optional[FederatedReleasePolicy] = None,
    ) -> None:
        self._store = store
        self._registry = registry or load_cohort_registry()
        self._policy = release_policy or load_release_policy()

    def start_run(
        self,
        *,
        cohort_id: str,
        cohort_revision: str,
        template_id: str,
        dimensions: Dict[str, str],
        bounded_parameters: Optional[Dict[str, Any]] = None,
        run_id: Optional[str] = None,
    ) -> str:
        err = self._registry.validate_run_request(
            cohort_id=cohort_id,
            cohort_revision=cohort_revision,
            template_id=template_id,
            dimensions=dimensions,
        )
        if err:
            raise ValueError(err)
        rid = run_id or str(uuid.uuid4())
        self._store.save_run(
            run_id=rid,
            cohort_id=cohort_id,
            cohort_revision=cohort_revision,
            template_id=template_id,
            dimensions=dimensions,
            bounded_parameters=bounded_parameters or {},
            created_at=_utc_now(),
        )
        return rid

    def dispatch_site(
        self,
        *,
        run_id: str,
        site_id: str,
        grant_id: str,
        tenant_id: str,
        actor_id: str,
        execute_fn: SiteDispatchFn,
        force_redispatch: bool = False,
    ) -> Dict[str, Any]:
        if not force_redispatch:
            cached = self._store.get_site_response(run_id=run_id, site_id=site_id)
            if cached is not None:
                return {"idempotent_replay": True, "envelope": cached}

        run = self._store.get_run(run_id)
        if run is None:
            raise KeyError(f"unknown run_id {run_id!r}")

        envelope = execute_fn(
            run_id=run_id,
            grant_id=grant_id,
            tenant_id=tenant_id,
            actor_id=actor_id,
            cohort_id=run["cohort_id"],
            cohort_revision=run["cohort_revision"],
            template_id=run["template_id"],
            dimensions=run["dimensions"],
            bounded_parameters=run["bounded_parameters"],
        )
        violations = assert_coordinator_safe_envelope(envelope)
        if violations:
            raise RuntimeError(f"site returned disallowed envelope: {violations}")

        self._store.save_site_response(run_id=run_id, site_id=site_id, envelope=envelope)
        return {"idempotent_replay": False, "envelope": envelope}

    def summarize_run(self, run_id: str) -> Dict[str, Any]:
        run = self._store.get_run(run_id)
        if run is None:
            raise KeyError(f"unknown run_id {run_id!r}")
        responses = self._store.list_site_responses(run_id)
        envelopes = [r["envelope"] for r in responses]
        summary = build_coordinator_summary(envelopes)
        return {"run": run, "summary": summary, "persisted_envelopes": envelopes}

    def persisted_data_audit(self, run_id: str) -> Dict[str, Any]:
        """Prove coordinator DB holds only allowed aggregate shapes."""
        blobs = self._store.list_site_responses(run_id)
        issues: List[str] = []
        for item in blobs:
            issues.extend(assert_coordinator_safe_envelope(item["envelope"]))
        return {"run_id": run_id, "site_count": len(blobs), "envelope_violations": issues}