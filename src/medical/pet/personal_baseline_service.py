"""PET Personal Baseline service — authorized checkpoint reads and timeline integration."""

from __future__ import annotations

from functools import lru_cache
from typing import Any, Callable, Dict, List, Optional

from src.medical.pet.baseline_store import PetBaselineStore, get_pet_baseline_store
from src.medical.pet.personal_baseline import PersonalBaselineEngine, PersonalBaselineResult
from src.medical.pet.synthetic_hba1c import corpus_without_bad_unit, demo_hba1c_observation_corpus
from src.medical.workflow.principal import MedxWorkflowPrincipal


class PersonalBaselineService:
    def __init__(
        self,
        store: Optional[PetBaselineStore] = None,
        engine: Optional[PersonalBaselineEngine] = None,
    ) -> None:
        self._store = store or get_pet_baseline_store()
        self._engine = engine or PersonalBaselineEngine()

    @property
    def store(self) -> PetBaselineStore:
        return self._store

    def allows_source(self, principal: MedxWorkflowPrincipal) -> Callable[[str], bool]:
        return principal.allows_source

    def seed_demo_observations(self, patient_id: str, *, include_bad_unit: bool = True) -> int:
        obs = (
            demo_hba1c_observation_corpus(patient_id)
            if include_bad_unit
            else corpus_without_bad_unit(patient_id)
        )
        return self._store.upsert_observations(obs)

    def compute_and_persist(
        self,
        *,
        principal: MedxWorkflowPrincipal,
        patient_id: str,
        measurement_code: str = "4548-4",
        checkpoint_at: str,
        change_trigger: str = "checkpoint",
        use_prior: bool = True,
    ) -> Dict[str, Any]:
        if not principal.allows_patient(patient_id):
            raise PermissionError("patient_grant_denied")
        observations = self._store.list_observations(
            patient_id=patient_id, measurement_code=measurement_code
        )
        prior = self._store.latest_snapshot(patient_id=patient_id, measurement_code=measurement_code)
        if not use_prior:
            prior = None
        result = self._engine.compute(
            patient_id=patient_id,
            observations=observations,
            measurement_code=measurement_code,
            checkpoint_at=checkpoint_at,
            allows_source=self.allows_source(principal),
            prior_result=prior,
            change_trigger=change_trigger,
        )
        snapshot_id = self._store.persist_snapshot(result)
        payload = result.to_dict()
        payload["snapshot_id"] = snapshot_id
        payload["grants"] = {
            "actor_id": principal.actor_id,
            "source_grants_enforced": True,
        }
        return payload

    def replay_snapshot(
        self, *, principal: MedxWorkflowPrincipal, patient_id: str, content_hash: str, measurement_code: str
    ) -> Optional[Dict[str, Any]]:
        if not principal.allows_patient(patient_id):
            raise PermissionError("patient_grant_denied")
        stored = self._store.get_snapshot_by_hash(
            patient_id=patient_id, measurement_code=measurement_code, content_hash=content_hash
        )
        return stored

    def timeline_payload(self, *, principal: MedxWorkflowPrincipal, patient_id: str) -> List[Dict[str, Any]]:
        if not principal.allows_patient(patient_id):
            raise PermissionError("patient_grant_denied")
        return self._store.timeline_baselines(patient_id=patient_id)

    def evidence_for_revision(
        self, *, principal: MedxWorkflowPrincipal, patient_id: str, revision_id: str
    ) -> Optional[Dict[str, Any]]:
        if not principal.allows_patient(patient_id):
            raise PermissionError("patient_grant_denied")
        for obs in self._store.list_observations(patient_id=patient_id):
            if obs.revision_id == revision_id:
                if not principal.allows_source(obs.source_id):
                    return {"revision_id": revision_id, "access": "denied", "reason": "source_grant_revoked"}
                return {"access": "ok", "observation": obs.to_evidence_dict()}
        return None


@lru_cache(maxsize=1)
def get_personal_baseline_service() -> PersonalBaselineService:
    return PersonalBaselineService()