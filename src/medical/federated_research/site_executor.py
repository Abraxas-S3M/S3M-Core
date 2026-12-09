"""Execute approved query templates locally — authorization and release policy at the site boundary."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Optional

from src.medical.federated_research.cohort_definitions import CohortRegistry, load_cohort_registry
from src.medical.federated_research.models import (
    CompatibilityMetadata,
    CoverageMetadata,
    FederatedSiteAggregateV1,
    ProvenanceMetadata,
    SiteRunStatus,
    redact_site_diagnostics_for_export,
)
from src.medical.federated_research.release_policy import (
    FederatedReleasePolicy,
    apply_release_policy_to_counts,
    load_release_policy,
)
from src.medical.federated_research.site_store import FederatedSiteStore


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class FederatedSiteExecutor:
    def __init__(
        self,
        store: FederatedSiteStore,
        *,
        registry: Optional[CohortRegistry] = None,
        release_policy: Optional[FederatedReleasePolicy] = None,
    ) -> None:
        self._store = store
        self._registry = registry or load_cohort_registry()
        self._policy = release_policy or load_release_policy()

    def execute(
        self,
        *,
        run_id: str,
        grant_id: str,
        tenant_id: str,
        actor_id: str,
        cohort_id: str,
        cohort_revision: str,
        template_id: str,
        dimensions: Dict[str, str],
        bounded_parameters: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Return coordinator-safe aggregate envelope only."""
        _ = bounded_parameters  # reserved for future bounded windows; must stay in approved set
        fingerprint = self._policy.query_fingerprint(template_id=template_id, dimensions=dimensions)
        site_cfg = self._store.get_config("site") or {}
        site_id = str(site_cfg.get("site_id") or "unknown-site")
        data_checkpoint = str(site_cfg.get("data_checkpoint") or "unknown-checkpoint")

        if not site_cfg.get("available", True):
            envelope = self._build_envelope(
                site_id=site_id,
                run_id=run_id,
                cohort_id=cohort_id,
                cohort_revision=cohort_revision,
                outcome_version=dimensions.get("outcome_definition_version", ""),
                data_checkpoint=data_checkpoint,
                combination_group=f"{cohort_id}:{cohort_revision}",
                status=SiteRunStatus.UNAVAILABLE,
                aggregates={},
                coverage=CoverageMetadata(denominator_comparable=False, coverage_note="site unavailable"),
                template_id=template_id,
                grant_id=grant_id,
                combinable=False,
                incompatibility_reason="site unavailable",
            )
            return redact_site_diagnostics_for_export(envelope.model_dump())

        registry_err = self._registry.validate_run_request(
            cohort_id=cohort_id,
            cohort_revision=cohort_revision,
            template_id=template_id,
            dimensions=dimensions,
        )
        if registry_err:
            envelope = self._build_envelope(
                site_id=site_id,
                run_id=run_id,
                cohort_id=cohort_id,
                cohort_revision=cohort_revision,
                outcome_version=dimensions.get("outcome_definition_version", ""),
                data_checkpoint=data_checkpoint,
                combination_group=f"{cohort_id}:{cohort_revision}",
                status=SiteRunStatus.INCOMPLETE,
                aggregates={},
                coverage=CoverageMetadata(denominator_comparable=False, coverage_note=registry_err),
                template_id=template_id,
                grant_id=grant_id,
                combinable=False,
                incompatibility_reason=registry_err,
            )
            self._audit(run_id, template_id, fingerprint, SiteRunStatus.INCOMPLETE.value)
            return redact_site_diagnostics_for_export(envelope.model_dump())

        grant = self._store.get_grant(grant_id)
        if grant is None or not grant.active:
            envelope = self._build_envelope(
                site_id=site_id,
                run_id=run_id,
                cohort_id=cohort_id,
                cohort_revision=cohort_revision,
                outcome_version=dimensions.get("outcome_definition_version", ""),
                data_checkpoint=data_checkpoint,
                combination_group=f"{cohort_id}:{cohort_revision}",
                status=SiteRunStatus.AUTHORIZATION_DENIED,
                aggregates={},
                coverage=CoverageMetadata(denominator_comparable=False, coverage_note="grant missing or inactive"),
                template_id=template_id,
                grant_id=grant_id,
                combinable=False,
                incompatibility_reason="authorization denied",
            )
            self._audit(run_id, template_id, fingerprint, SiteRunStatus.AUTHORIZATION_DENIED.value)
            return redact_site_diagnostics_for_export(envelope.model_dump())

        if grant.tenant_id != tenant_id or grant.actor_id != actor_id:
            envelope = self._build_envelope(
                site_id=site_id,
                run_id=run_id,
                cohort_id=cohort_id,
                cohort_revision=cohort_revision,
                outcome_version=dimensions.get("outcome_definition_version", ""),
                data_checkpoint=data_checkpoint,
                combination_group=f"{cohort_id}:{cohort_revision}",
                status=SiteRunStatus.AUTHORIZATION_DENIED,
                aggregates={},
                coverage=CoverageMetadata(denominator_comparable=False, coverage_note="principal mismatch"),
                template_id=template_id,
                grant_id=grant_id,
                combinable=False,
                incompatibility_reason="authorization denied",
            )
            self._audit(run_id, template_id, fingerprint, SiteRunStatus.AUTHORIZATION_DENIED.value)
            return redact_site_diagnostics_for_export(envelope.model_dump())

        if template_id not in grant.template_ids:
            envelope = self._build_envelope(
                site_id=site_id,
                run_id=run_id,
                cohort_id=cohort_id,
                cohort_revision=cohort_revision,
                outcome_version=dimensions.get("outcome_definition_version", ""),
                data_checkpoint=data_checkpoint,
                combination_group=f"{cohort_id}:{cohort_revision}",
                status=SiteRunStatus.AUTHORIZATION_DENIED,
                aggregates={},
                coverage=CoverageMetadata(denominator_comparable=False, coverage_note="template not in grant"),
                template_id=template_id,
                grant_id=grant_id,
                combinable=False,
                incompatibility_reason="authorization denied",
            )
            self._audit(run_id, template_id, fingerprint, SiteRunStatus.AUTHORIZATION_DENIED.value)
            return redact_site_diagnostics_for_export(envelope.model_dump())

        equiv = self._store.equivalent_query_count(run_id=run_id, fingerprint=fingerprint)
        if equiv >= self._policy.max_equivalent_queries_per_run:
            envelope = self._build_envelope(
                site_id=site_id,
                run_id=run_id,
                cohort_id=cohort_id,
                cohort_revision=cohort_revision,
                outcome_version=dimensions.get("outcome_definition_version", ""),
                data_checkpoint=data_checkpoint,
                combination_group=f"{cohort_id}:{cohort_revision}",
                status=SiteRunStatus.SUPPRESSED,
                aggregates={},
                coverage=CoverageMetadata(
                    denominator_comparable=True,
                    coverage_note="equivalent query budget exhausted — suppressed to block refinement",
                ),
                template_id=template_id,
                grant_id=grant_id,
                combinable=False,
                incompatibility_reason="query budget",
            )
            self._audit(run_id, template_id, fingerprint, SiteRunStatus.SUPPRESSED.value)
            return redact_site_diagnostics_for_export(envelope.model_dump())

        if site_cfg.get("force_partial"):
            envelope = self._build_envelope(
                site_id=site_id,
                run_id=run_id,
                cohort_id=cohort_id,
                cohort_revision=cohort_revision,
                outcome_version=grant.outcome_definition_version,
                data_checkpoint=data_checkpoint,
                combination_group=f"{cohort_id}:{cohort_revision}",
                status=SiteRunStatus.INCOMPLETE,
                aggregates={},
                coverage=CoverageMetadata(
                    denominator_comparable=False,
                    coverage_note="partial execution — denominators withheld",
                ),
                template_id=template_id,
                grant_id=grant_id,
                combinable=False,
                incompatibility_reason="partial completion",
            )
            self._audit(run_id, template_id, fingerprint, SiteRunStatus.INCOMPLETE.value)
            return redact_site_diagnostics_for_export(envelope.model_dump())

        qtpl = self._registry.query_template(template_id)
        metrics = self._store.cohort_metrics()
        # Row-level tokens remain in site store only; diagnostic_log would list them — never attached.
        diagnostic_log = {"patient_tokens": metrics.pop("patient_tokens", [])}

        outcome_version = grant.outcome_definition_version
        combination_group = f"{cohort_id}:{cohort_revision}:{outcome_version}"
        dimension_outcome = dimensions.get("outcome_definition_version", "")
        combinable = dimension_outcome == outcome_version
        incompatibility = None if combinable else "requested dimension outcome version does not match site grant"

        status, aggregates, coverage_dict = apply_release_policy_to_counts(
            policy=self._policy,
            eligible=metrics["eligible"],
            observed=metrics["observed"],
            mean_days=metrics["mean_days"],
            permitted_keys=qtpl.permitted_aggregates,
        )
        if metrics["not_yet_due"] or metrics["follow_up_incomplete"]:
            coverage_dict["not_yet_due"] = metrics["not_yet_due"]
            coverage_dict["follow_up_incomplete"] = metrics["follow_up_incomplete"]

        coverage = CoverageMetadata(**coverage_dict)
        if not combinable:
            status = SiteRunStatus.INCOMPLETE
            aggregates = {}
            coverage = CoverageMetadata(
                denominator_comparable=False,
                coverage_note=incompatibility,
                eligible_patients=metrics["eligible"],
            )

        envelope = self._build_envelope(
            site_id=site_id,
            run_id=run_id,
            cohort_id=cohort_id,
            cohort_revision=cohort_revision,
            outcome_version=outcome_version,
            data_checkpoint=data_checkpoint,
            combination_group=combination_group,
            status=status,
            aggregates=aggregates,
            coverage=coverage,
            template_id=template_id,
            grant_id=grant_id,
            combinable=combinable and status == SiteRunStatus.COMPLETED,
            incompatibility_reason=incompatibility,
        )
        self._audit(run_id, template_id, fingerprint, status.value)
        result = redact_site_diagnostics_for_export(envelope.model_dump())
        assert "patient_tokens" not in str(result)
        assert diagnostic_log  # referenced so linters know local-only diagnostics are intentional
        return result

    def _audit(self, run_id: str, template_id: str, fingerprint: str, status: str) -> None:
        self._store.record_query_audit(
            run_id=run_id,
            template_id=template_id,
            fingerprint=fingerprint,
            status=status,
            created_at=_utc_now(),
        )

    def _build_envelope(
        self,
        *,
        site_id: str,
        run_id: str,
        cohort_id: str,
        cohort_revision: str,
        outcome_version: str,
        data_checkpoint: str,
        combination_group: str,
        status: SiteRunStatus,
        aggregates: Dict[str, Any],
        coverage: CoverageMetadata,
        template_id: str,
        grant_id: Optional[str],
        combinable: bool,
        incompatibility_reason: Optional[str],
    ) -> FederatedSiteAggregateV1:
        return FederatedSiteAggregateV1(
            site_id=site_id,
            run_id=run_id,
            approved_cohort_id=cohort_id,
            approved_cohort_revision=cohort_revision,
            outcome_definition_version=outcome_version,
            data_checkpoint=data_checkpoint,
            compatibility=CompatibilityMetadata(
                combination_group=combination_group,
                outcome_definition_version=outcome_version,
                cohort_revision=cohort_revision,
                combinable_with_peer=combinable,
                incompatibility_reason=incompatibility_reason,
            ),
            coverage=coverage,
            status=status,
            aggregates=aggregates,
            provenance=ProvenanceMetadata(
                query_template_id=template_id,
                release_policy_version=self._policy.policy_version,
                executed_at=_utc_now(),
                grant_id=grant_id,
            ),
            diagnostic_suppressed=True,
        )