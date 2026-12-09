"""Patient companion synthetic workflow — request, response, clinician review (Prompt 23)."""

from __future__ import annotations

import json
from typing import Any, Dict

from src.medical.pilot.companion_store import PatientCompanionStore, get_companion_store
from src.medical.pilot.constants import PATIENT_COMPANION_SEED
from src.medical.synthetic_case.constants import DEMO06_PATIENT_ID


def _load_seed() -> Dict[str, Any]:
    return json.loads(PATIENT_COMPANION_SEED.read_text(encoding="utf-8"))


class PatientCompanionService:
    def __init__(self, store: PatientCompanionStore | None = None) -> None:
        self._store_override = store

    @property
    def _store(self) -> PatientCompanionStore:
        return self._store_override or get_companion_store()

    def seed_from_fixture(self) -> Dict[str, Any]:
        seed = _load_seed()
        thread_id = str(seed["thread_id"])
        existing = self._store.follow_up_state(thread_id=thread_id)
        if existing.get("status") != "empty":
            return {"seed": seed, "request": existing.get("request"), "already_seeded": True}
        req = seed["initial_request"]
        created = self._store.create_request(
            request_id=str(req["request_id"]),
            patient_id=str(seed.get("patient_id") or DEMO06_PATIENT_ID),
            thread_id=str(seed["thread_id"]),
            kind=str(req["kind"]),
            prompt=str(req["prompt"]),
        )
        return {"seed": seed, "request": created.__dict__}

    def request_update(
        self, *, thread_id: str, kind: str, prompt: str, request_id: str
    ) -> Dict[str, Any]:
        created = self._store.create_request(
            request_id=request_id,
            patient_id=DEMO06_PATIENT_ID,
            thread_id=thread_id,
            kind=kind,
            prompt=prompt,
        )
        return {"request": created.__dict__}

    def capture_synthetic_response(self, *, request_id: str, response_id: str) -> Dict[str, Any]:
        body = (
            "SYNTHETIC — Your amended CT report shortened follow-up to 3 months for the 8 mm RUL nodule. "
            "This is not a treatment order; your care team must confirm next steps."
        )
        captured = self._store.capture_response(response_id=response_id, request_id=request_id, body=body)
        return captured

    def clinician_review(self, *, request_id: str, clinician_id: str, review_id: str) -> Dict[str, Any]:
        return self._store.submit_clinician_review(
            review_id=review_id,
            request_id=request_id,
            clinician_id=clinician_id,
            decision="approved_for_patient_view",
        )

    def follow_up_state(self, *, thread_id: str) -> Dict[str, Any]:
        return self._store.follow_up_state(thread_id=thread_id)