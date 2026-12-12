"""Orchestrates MEDX pilot rehearsal tracks and resilience battery (Prompts 21–27)."""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Any, Dict, Optional

from src.medical.pilot.clinician_track import ClinicianTrackRunner
from src.medical.pilot.companion_store import clear_companion_store_cache, get_companion_store
from src.medical.pilot.constants import PILOT_SYNTHETIC_LABEL, PROMPT_SCOPE
from src.medical.pilot.genetics_store import clear_genetics_store_cache, get_genetics_store, load_genomic_fixture
from src.medical.pilot.patient_companion import PatientCompanionService
from src.medical.pilot.research_store import clear_research_store_cache, get_research_store, load_research_fixtures
from src.medical.pilot.resilience import ResilienceBattery
from src.medical.pilot.scorecard import ReadinessScorecardBuilder
from src.medical.pilot.store_layout import PilotStoreLayout, apply_layout, default_layout
from src.medical.synthetic_case.service import get_synthetic_case_service
from src.medical.case.service import clear_medx_case_service_caches
from src.medical.fhir.store import clear_intake_store_singleton
from src.medical.persistence.store import clear_medx_store_singleton
from src.medical.handoff.arbitration_service import clear_evidence_arbitration_service_cache
from src.medical.workflow.change_brief_service import get_medx_change_brief_service
from src.medical.workflow.review_factory import reset_review_service_caches


def _clear_service_caches() -> None:
    clear_medx_store_singleton()
    clear_intake_store_singleton()
    clear_companion_store_cache()
    clear_genetics_store_cache()
    clear_research_store_cache()
    clear_evidence_arbitration_service_cache()
    reset_review_service_caches()
    get_medx_change_brief_service.cache_clear()  # type: ignore[attr-defined]
    get_synthetic_case_service.cache_clear()  # type: ignore[attr-defined]
    get_pilot_rehearsal.cache_clear()  # type: ignore[attr-defined]
    clear_medx_case_service_caches()


class MedxPilotRehearsal:
    def __init__(self, layout: Optional[PilotStoreLayout] = None) -> None:
        self.layout = layout or default_layout()
        self._companion = PatientCompanionService()
        self._clinician = ClinicianTrackRunner()

    def reset_all_stores(self) -> Dict[str, Any]:
        self.layout.ensure_dirs()
        self.layout.unlink_all()
        _clear_service_caches()
        apply_layout(self.layout)
        get_companion_store().reset_all()
        get_genetics_store().reset_all()
        get_research_store().reset_all()
        return {"reset": True, "store_root": str(self.layout.root), "synthetic_label": PILOT_SYNTHETIC_LABEL}

    def seed_companion_genetics_research(self) -> Dict[str, Any]:
        companion = self._companion.seed_from_fixture()
        genetics_store = get_genetics_store()
        v1 = load_genomic_fixture("v1")
        genetics_store.ingest_revision(v1)
        for row in load_research_fixtures():
            get_research_store().register_aggregate(row)
        return {
            "companion": companion,
            "genomics_initial": v1.get("evidence_revision_id"),
            "research_sites": [row["site_id"] for row in load_research_fixtures()],
        }

    def run_patient_track(self) -> Dict[str, Any]:
        seed_doc = self._companion.seed_from_fixture()
        thread_id = str(seed_doc["seed"]["thread_id"])
        request_id = str(seed_doc["seed"]["initial_request"]["request_id"])
        captured = self._companion.capture_synthetic_response(
            request_id=request_id, response_id="pc-resp-001"
        )
        reviewed = self._companion.clinician_review(
            request_id=request_id, clinician_id="care-team-coordinator", review_id="pc-rev-001"
        )
        state = self._companion.follow_up_state(thread_id=thread_id)
        return {
            "request_id": request_id,
            "captured": captured.get("response_id"),
            "review_id": reviewed.get("review_id"),
            "follow_up_status": state.get("follow_up_status"),
        }

    def run_research_track(self) -> Dict[str, Any]:
        store = get_research_store()
        for row in load_research_fixtures():
            store.register_aggregate(row)
        comparison = store.compare_sites(
            cohort_id="cohort-demo06-pulm-nodule",
            site_a="research-site-alpha",
            site_b="research-site-beta",
        )
        alpha = store.reproduce_reviewed_result(
            site_id="research-site-alpha", cohort_id="cohort-demo06-pulm-nodule"
        )
        beta_view = store.site_isolated_view(
            site_id="research-site-beta", cohort_id="cohort-demo06-pulm-nodule"
        )
        return {
            "comparison": comparison,
            "reproduced_alpha": alpha.get("matches_fixture"),
            "beta_isolated": beta_view.get("found"),
        }

    def run_genetics_track(self) -> Dict[str, Any]:
        store = get_genetics_store()
        store.ingest_revision(load_genomic_fixture("v1"))
        release = store.apply_curator_release(load_genomic_fixture("v2"))
        explain = store.explain_new_review(variant_id="var-BRCA1-demo-syn")
        return {
            "curator_release": release.get("why"),
            "new_review_required": release.get("review_required"),
            "explanation": explain.get("mandatory_review"),
        }

    def run_clinician_track(self) -> Dict[str, Any]:
        return self._clinician.run_import_and_specialist_review()

    def run_resilience(self) -> Dict[str, Any]:
        return ResilienceBattery(self.layout).run_all()

    def save_checkpoint(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        self.layout.checkpoint_file.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
        return {"checkpoint_path": str(self.layout.checkpoint_file)}

    def load_checkpoint(self) -> Dict[str, Any]:
        if not self.layout.checkpoint_file.is_file():
            return {}
        return json.loads(self.layout.checkpoint_file.read_text(encoding="utf-8"))

    def run_full_rehearsal(self, *, write_scorecard: bool = True, run_pytest: bool = False) -> Dict[str, Any]:
        self.reset_all_stores()
        seed = self.seed_companion_genetics_research()
        clinician = self.run_clinician_track()
        patient = self.run_patient_track()
        research = self.run_research_track()
        genetics = self.run_genetics_track()
        resilience = self.run_resilience()
        body = {
            "synthetic_label": PILOT_SYNTHETIC_LABEL,
            "prompt_scope": PROMPT_SCOPE,
            "seed": seed,
            "tracks": {
                "clinician": clinician,
                "patient": patient,
                "research": research,
                "genetics": genetics,
            },
            "resilience": resilience,
        }
        self.save_checkpoint(body)
        if write_scorecard:
            builder = ReadinessScorecardBuilder(layout=self.layout)
            body["readiness_scorecard"] = builder.build_from_rehearsal(body, run_pytest=run_pytest)
        return body


@lru_cache(maxsize=1)
def get_pilot_rehearsal() -> MedxPilotRehearsal:
    return MedxPilotRehearsal()