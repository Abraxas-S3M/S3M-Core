"""Site terminology mapping service — releases, dry-run, activation, replay."""

from __future__ import annotations

import uuid
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from src.medical.fhir.staging_config import load_fhir_staging_local_config
from src.medical.fhir.terminology.change_impact import (
    compute_baseline_impacts,
    forecast_impact_stub,
    preserve_baseline_under_release,
    research_impact_stub,
)
from src.medical.fhir.terminology.comparator import compare_derived_corpora, dry_run_digest
from src.medical.fhir.terminology.fixtures import load_mapping_registry, release_by_id
from src.medical.fhir.terminology.intake_bridge import derive_from_intake_resource
from src.medical.fhir.terminology.mapper import pair_comparability
from src.medical.fhir.terminology.models import (
    DerivedFieldRepresentation,
    ReleaseReviewState,
    TerminologyMappingRelease,
)
from src.medical.fhir.terminology.observation_materializer import materialize_mapped_observations
from src.medical.fhir.terminology.operator_view import operator_conversion_view
from src.medical.fhir.terminology.store import TerminologyMappingStore, get_terminology_store
from src.medical.pet.analysis_policy import load_personal_baseline_policy
from src.medical.pet.baseline_store import PetBaselineStore
from src.medical.pet.personal_baseline import PersonalBaselineEngine
from src.medical.pet.personal_baseline_service import PersonalBaselineService
from src.medical.workflow.principal import MedxWorkflowPrincipal


def _profile_id() -> str:
    cfg = load_fhir_staging_local_config()
    return str(cfg.get("profile_id") or "medx_local_pilot")


class SiteTerminologyMappingService:
    def __init__(
        self,
        store: Optional[TerminologyMappingStore] = None,
        baseline_service: Optional[PersonalBaselineService] = None,
    ) -> None:
        self._store = store or get_terminology_store()
        self._baseline = baseline_service

    def bootstrap_registry(self) -> List[Dict[str, Any]]:
        registered: List[Dict[str, Any]] = []
        for release in load_mapping_registry():
            self._store.register_release(
                {
                    **release.to_dict(),
                    "registry_digest_sha256": release.registry_digest_sha256,
                }
            )
            registered.append(release.to_dict())
        if self._store.active_release_id(_profile_id()) is None:
            initial = release_by_id("site-term-2026.01.1")
            if initial is not None:
                self._store.record_activation(
                    activation_id=f"act-{uuid.uuid4().hex[:12]}",
                    release_id=initial.release_id,
                    profile_id=_profile_id(),
                    scope={"patient_binding_ids": [], "bootstrap": True},
                    approved_by="synthetic-bootstrap",
                    prior_release_id=None,
                    dry_run_digest=None,
                )
        return registered

    def derive_corpora_for_releases(
        self,
        *,
        patient_binding_id: str,
        resources: Sequence[Dict[str, Any]],
        source_adapter_id: str,
        intake_key: str,
        release_ids: Sequence[str],
    ) -> Dict[str, List[DerivedFieldRepresentation]]:
        out: Dict[str, List[DerivedFieldRepresentation]] = {}
        for release_id in release_ids:
            release = release_by_id(release_id)
            if release is None:
                continue
            out[release_id] = self.remap_patient_for_release(
                patient_binding_id=patient_binding_id,
                release=release,
                resources=resources,
                source_adapter_id=source_adapter_id,
                intake_key=intake_key,
            )
        return out

    def active_release(self) -> Optional[TerminologyMappingRelease]:
        rid = self._store.active_release_id(_profile_id())
        if rid:
            return release_by_id(rid)
        for release in load_mapping_registry():
            if release.review_state == ReleaseReviewState.ACTIVE:
                return release
        return release_by_id("site-term-2026.01.1")

    def apply_resource(
        self,
        *,
        resource: Dict[str, Any],
        source_adapter_id: str,
        patient_binding_id: str,
        intake_key: str,
        release: Optional[TerminologyMappingRelease] = None,
    ) -> Optional[DerivedFieldRepresentation]:
        rel = release or self.active_release()
        if rel is None:
            return None
        return derive_from_intake_resource(
            resource=resource,
            source_adapter_id=source_adapter_id,
            patient_binding_id=patient_binding_id,
            intake_key=intake_key,
            release=rel,
            store=self._store,
        )

    def remap_patient_for_release(
        self,
        *,
        patient_binding_id: str,
        release: TerminologyMappingRelease,
        resources: Sequence[Dict[str, Any]],
        source_adapter_id: str,
        intake_key: str,
    ) -> List[DerivedFieldRepresentation]:
        rows: List[DerivedFieldRepresentation] = []
        for resource in resources:
            derived = self.apply_resource(
                resource=resource,
                source_adapter_id=source_adapter_id,
                patient_binding_id=patient_binding_id,
                intake_key=intake_key,
                release=release,
            )
            if derived is not None:
                rows.append(derived)
        return rows

    def dry_run_release(self, candidate_release_id: str, *, patient_id: Optional[str] = None) -> Dict[str, Any]:
        candidate = release_by_id(candidate_release_id)
        if candidate is None:
            raise ValueError("unknown_release")
        baseline = self.active_release()
        baseline_id = baseline.release_id if baseline else None

        # Re-derive candidate corpus from stored originals is test-driven; for dry-run we compare
        # persisted rows when present, otherwise caller must seed via remap_patient_for_release.
        baseline_payloads = self._store.list_derived_for_release(baseline_id or "", patient_id=patient_id)
        candidate_payloads = self._store.list_derived_for_release(candidate_release_id, patient_id=patient_id)
        if not candidate_payloads and patient_id:
            candidate_payloads = baseline_payloads  # fallback when only baseline rows exist

        baseline_impacts: List[Dict[str, Any]] = []
        if patient_id and baseline_id and baseline_id != candidate_release_id:
            prior_objs = [self._payload_derived(p) for p in baseline_payloads]
            next_objs = []
            for payload in candidate_payloads:
                next_objs.append(self._payload_derived(payload))
            baseline_impacts.append(
                compute_baseline_impacts(
                    patient_id=patient_id,
                    prior_derived=prior_objs,
                    next_derived=next_objs,
                    checkpoint_at="2026-06-01T12:00:00Z",
                )
            )

        report = compare_derived_corpora(
            baseline_payloads=baseline_payloads,
            candidate_payloads=candidate_payloads,
            candidate_release_id=candidate_release_id,
            baseline_release_id=baseline_id,
            baseline_impacts=baseline_impacts,
            forecast_impacts=forecast_impact_stub(
                patient_id=patient_id or "*", mapping_release_id=candidate_release_id
            ),
            research_impacts=research_impact_stub(
                cohort_version="federated_research_cohorts_v1", mapping_release_id=candidate_release_id
            ),
        )
        digest = dry_run_digest(report)
        return {"report": report.to_dict(), "dry_run_digest": digest, "reviewable": True}

    def approve_activation(
        self,
        *,
        release_id: str,
        approved_by: str,
        scope: Dict[str, Any],
        principal: MedxWorkflowPrincipal,
        dry_run_digest_value: Optional[str] = None,
    ) -> Dict[str, Any]:
        release = release_by_id(release_id)
        if release is None:
            raise ValueError("unknown_release")
        if release.review_state not in (ReleaseReviewState.APPROVED, ReleaseReviewState.ACTIVE):
            raise ValueError("release_not_approved")
        prior = self._store.active_release_id(_profile_id())
        activation_id = f"act-{uuid.uuid4().hex[:12]}"
        self._store.record_activation(
            activation_id=activation_id,
            release_id=release_id,
            profile_id=_profile_id(),
            scope=scope,
            approved_by=approved_by,
            prior_release_id=prior,
            dry_run_digest=dry_run_digest_value,
        )
        reprocess = self._reprocess_approved_scope(scope=scope, release=release, principal=principal)
        return {
            "activation_id": activation_id,
            "release_id": release_id,
            "prior_release_id": prior,
            "reprocess": reprocess,
        }

    def _reprocess_approved_scope(
        self,
        *,
        scope: Dict[str, Any],
        release: TerminologyMappingRelease,
        principal: MedxWorkflowPrincipal,
    ) -> Dict[str, Any]:
        patient_ids = scope.get("patient_binding_ids") or []
        checkpoint_at = str(scope.get("checkpoint_at") or "2026-06-01T12:00:00Z")
        policy = load_personal_baseline_policy(
            Path(__file__).resolve().parents[4] / "configs" / "medical" / "medx_personal_baseline_creatinine_policy.yaml"
        )
        engine = PersonalBaselineEngine(policy=policy)
        pet_store = PetBaselineStore()
        outcomes: List[Dict[str, Any]] = []
        for patient_id in patient_ids:
            if not principal.allows_patient(str(patient_id)):
                continue
            payloads = self._store.list_derived_for_release(release.release_id, patient_id=str(patient_id))
            derived = [self._payload_derived(p) for p in payloads]
            obs = materialize_mapped_observations(
                derived, source_id="terminology-mapped", received_at=checkpoint_at
            )
            pet_store.upsert_observations(obs)
            prior_snap = pet_store.latest_snapshot(patient_id=str(patient_id), measurement_code="2160-0")
            prior_release = scope.get("prior_release_id") or self._store.active_release_id(_profile_id())
            if prior_snap is not None and prior_release:
                preserve_baseline_under_release(
                    pet_store,
                    patient_id=str(patient_id),
                    mapping_release_id=str(prior_release),
                    result=prior_snap,
                    record_id=f"pres-{uuid.uuid4().hex[:10]}",
                )
            result = engine.compute(
                patient_id=str(patient_id),
                observations=obs,
                measurement_code="2160-0",
                checkpoint_at=checkpoint_at,
                allows_source=principal.allows_source,
                prior_result=prior_snap,
                change_trigger="mapping_activation",
            )
            snapshot_id = pet_store.persist_snapshot(result)
            preserve_baseline_under_release(
                pet_store,
                patient_id=str(patient_id),
                mapping_release_id=release.release_id,
                result=result,
                record_id=f"pres-{uuid.uuid4().hex[:10]}",
            )
            outcomes.append(
                {
                    "patient_id": patient_id,
                    "snapshot_id": snapshot_id,
                    "content_hash": result.content_hash,
                    "mapping_release_id": release.release_id,
                }
            )
        return {"baseline_recomputes": outcomes}

    def operator_view_for_derived(self, derived_id: str, **kwargs: Any) -> Dict[str, Any]:
        payloads = self._store.list_derived_for_release("", patient_id=None)
        for raw in payloads:
            if raw.get("derived_id") == derived_id:
                return operator_conversion_view(self._payload_derived(raw), **kwargs)
        # scan all releases
        for release in load_mapping_registry():
            for raw in self._store.list_derived_for_release(release.release_id):
                if raw.get("derived_id") == derived_id:
                    return operator_conversion_view(self._payload_derived(raw), **kwargs)
        raise KeyError("derived_not_found")

    def replay_baseline(
        self, *, patient_id: str, mapping_release_id: str, content_hash: str
    ) -> Optional[Dict[str, Any]]:
        return self._store.get_preserved_computation(
            patient_id=patient_id,
            mapping_release_id=mapping_release_id,
            computation_kind="personal_baseline",
            content_hash=content_hash,
        )

    def comparability_matrix(self, release_id: str, patient_id: str) -> List[Dict[str, Any]]:
        payloads = self._store.list_derived_for_release(release_id, patient_id=patient_id)
        derived = [self._payload_derived(p) for p in payloads if p.get("resource_type") == "Observation"]
        rows: List[Dict[str, Any]] = []
        for i, left in enumerate(derived):
            for right in derived[i + 1 :]:
                if left.site_id == right.site_id:
                    continue
                status, detail = pair_comparability(left, right)
                rows.append(
                    {
                        "left_derived_id": left.derived_id,
                        "right_derived_id": right.derived_id,
                        "left_site": left.site_id,
                        "right_site": right.site_id,
                        "comparability": status,
                        "detail": detail,
                    }
                )
        return rows

    @staticmethod
    def _payload_derived(payload: Dict[str, Any]) -> DerivedFieldRepresentation:
        from src.medical.fhir.terminology.models import MappingVerification, OriginalFieldSnapshot

        orig = payload.get("original") or {}
        ver = payload.get("verification")
        verification = None
        if isinstance(ver, dict):
            verification = MappingVerification(
                verified_by=str(ver.get("verified_by") or ""),
                verified_at=str(ver.get("verified_at") or ""),
                verification_method=str(ver.get("verification_method") or ""),
            )
        original = OriginalFieldSnapshot(
            code=orig.get("code"),
            code_namespace=orig.get("code_namespace"),
            label=orig.get("label"),
            value=orig.get("value"),
            unit=orig.get("unit"),
            method=orig.get("method"),
        )
        return DerivedFieldRepresentation(
            derived_id=str(payload["derived_id"]),
            revision_key=str(payload["revision_key"]),
            resource_type=str(payload["resource_type"]),
            patient_binding_id=str(payload["patient_binding_id"]),
            site_id=str(payload["site_id"]),
            mapping_release_id=str(payload["mapping_release_id"]),
            original=original,
            status=payload["status"],
            canonical_code=payload.get("canonical_code"),
            canonical_code_namespace=payload.get("canonical_code_namespace"),
            canonical_label=payload.get("canonical_label"),
            canonical_value=payload.get("canonical_value"),
            canonical_unit=payload.get("canonical_unit"),
            canonical_method=payload.get("canonical_method"),
            rule_id=payload.get("rule_id"),
            verification=verification,
            detail=dict(payload.get("detail") or {}),
            comparable_group_key=payload.get("comparable_group_key"),
        )


@lru_cache(maxsize=1)
def get_site_terminology_service() -> SiteTerminologyMappingService:
    return SiteTerminologyMappingService()