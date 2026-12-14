"""Telehealth orchestration — visits, media tokens, compliance, and PET launch context."""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Any, Dict, List, Optional

from src.medical.evidence_twin import get_pet_service
from src.medical.platform_hooks import append_audit, has_consent, schedule_notification
from src.medical.telehealth.after_visit import AfterVisitService
from src.medical.telehealth.errors import RecordingConsentError  # noqa: F401 — re-exported for API/tests
from src.medical.telehealth.compliance_rules import evaluate_compliance
from src.medical.telehealth.media import get_media_provider, scoped_room_name
from src.medical.telehealth.models import VisitStatus, VisitType
from src.medical.telehealth.previsit import PrevisitService
from src.medical.telehealth.store import TelehealthStore, resolve_telehealth_db_path
from src.medical.telehealth.note_draft import VisitNoteDraftService
from src.medical.telehealth.transcription import TranscriptionService
from src.medical.telehealth.visits import VisitLifecycleError, VisitManager


class TelehealthService:
    def __init__(self, store: Optional[TelehealthStore] = None) -> None:
        if store is not None:
            self._store = store
        else:
            env = (os.environ.get("S3M_MEDX_TELEHEALTH_DB") or "").strip()
            self._store = TelehealthStore(env if env else resolve_telehealth_db_path())
        self._visits = VisitManager(self._store)
        self._previsit = PrevisitService(self._store)
        self._after = AfterVisitService(self._store)
        self._media = get_media_provider()
        self._transcription = TranscriptionService(self._store)
        self._visit_notes = VisitNoteDraftService(self._store)

    def launch_from_evidence_twin(
        self,
        *,
        tenant_id: str,
        patient_id: str,
        clinician_id: str,
        visit_type: VisitType,
        pet_patient_id: Optional[str] = None,
        pet_fact_refs: Optional[List[str]] = None,
        compliance_context: Optional[Dict[str, Any]] = None,
        evaluation_date: str = "2026-12-31",
    ) -> Dict[str, Any]:
        """Request a visit with PET context and run compliance checks before scheduling."""
        pet_id = pet_patient_id or patient_id
        refs = list(pet_fact_refs or [])
        if not refs:
            from src.medical.evidence_twin.fixtures import FEED_LAB_A, FEED_LAB_B

            pet = get_pet_service()
            timeline = pet.evidence_timeline(
                tenant_id=tenant_id,
                internal_patient_id=pet_id,
                granted_feed_ids={FEED_LAB_A, FEED_LAB_B},
            )
            refs = [str(item.get("fact_id") or item.get("resource_id") or "") for item in timeline[:3]]
            refs = [r for r in refs if r]

        visit = self._visits.request_visit(
            tenant_id=tenant_id,
            patient_id=patient_id,
            clinician_id=clinician_id,
            visit_type=visit_type,
            evidence_twin_patient_id=pet_id,
            pet_fact_refs=refs,
        )
        compliance = evaluate_compliance(
            evaluation_date=evaluation_date,
            visit_type=visit_type,
            context=compliance_context or {},
        )
        if any(r.outcome.value == "block" for r in compliance):
            self._visits.transition(visit.visit_id, VisitStatus.CANCELLED)
            append_audit("telehealth", "compliance_blocked", {"visit_id": visit.visit_id})
            return {"visit": visit.model_dump(), "compliance": [c.model_dump() for c in compliance], "blocked": True}

        scheduled = self._visits.transition(
            visit.visit_id,
            VisitStatus.SCHEDULED,
            scheduled_at=visit.created_at,
        )
        room = scoped_room_name(tenant_id=tenant_id, visit_id=visit.visit_id)
        scheduled.room_name = room
        scheduled.updated_at = scheduled.updated_at
        self._store.update_visit(scheduled)
        schedule_notification(
            tenant_id=tenant_id,
            recipient_id=patient_id,
            template_key="telehealth.visit_scheduled",
            payload={"visit_id": visit.visit_id},
        )
        return {
            "visit": scheduled.model_dump(),
            "compliance": [c.model_dump() for c in compliance],
            "blocked": False,
        }

    def join_token(
        self,
        visit_id: str,
        *,
        participant_identity: str,
        ttl_seconds: int = 600,
        audit_actor: str | None = None,
    ):
        visit = self._store.get_visit(visit_id)
        if visit is None:
            raise VisitLifecycleError("visit_not_found")
        room = visit.room_name or scoped_room_name(tenant_id=visit.tenant_id, visit_id=visit_id)
        token = self._media.issue_join_token(
            room_name=room,
            participant_identity=participant_identity,
            ttl_seconds=ttl_seconds,
        )
        append_audit(
            "telehealth",
            "join_token_issued",
            {
                "visit_id": visit_id,
                "participant_identity": participant_identity,
                "ttl_seconds": ttl_seconds,
                "audit_actor": audit_actor or participant_identity,
            },
        )
        if visit.status == VisitStatus.SCHEDULED:
            visit = self._visits.transition(visit_id, VisitStatus.CHECKED_IN)
        if visit.status == VisitStatus.CHECKED_IN:
            self._visits.transition(visit_id, VisitStatus.IN_PROGRESS)
        return token

    def start_recording(
        self,
        visit_id: str,
        *,
        tenant_id: str,
        patient_id: str,
    ) -> Dict[str, Any]:
        if not has_consent(tenant_id=tenant_id, subject_id=patient_id, category="recording", purpose="treatment"):
            raise RecordingConsentError("consent_required:recording:treatment")
        visit = self._store.get_visit(visit_id)
        if visit is None:
            raise VisitLifecycleError("visit_not_found")
        visit.recording_enabled = True
        self._store.update_visit(visit)
        append_audit("telehealth", "recording_started", {"visit_id": visit_id})
        return {"visit_id": visit_id, "recording_enabled": True}

    def ambient_transcribe_and_draft(
        self,
        visit_id: str,
        audio_bytes: bytes,
        *,
        tenant_id: str,
        patient_id: str,
        speaker_labels: bool = False,
        retention_seconds: int = 0,
    ) -> Dict[str, Any]:
        """Visit audio → local transcript → cited SOAP draft (recording consent required)."""
        result = self._transcription.transcribe_visit_audio(
            visit_id,
            audio_bytes,
            tenant_id=tenant_id,
            patient_id=patient_id,
            retention_seconds=retention_seconds,
            speaker_labels=speaker_labels,
        )
        visit = self._store.get_visit(visit_id)
        if visit is None:
            raise VisitLifecycleError("visit_not_found")
        note = self._visit_notes.draft_visit_note(visit, result.transcript)
        return {
            "transcript": result.transcript.model_dump(),
            "visit_note": note.model_dump(),
            "audio_path_deleted": result.audio_path_deleted,
        }

    def complete_visit(self, visit_id: str, *, locales: Optional[List[str]] = None) -> Dict[str, Any]:
        visit = self._visits.transition(visit_id, VisitStatus.COMPLETED)
        drafts = []
        for locale in locales or ["en", "ar"]:
            drafts.append(self._after.draft_summary(visit, locale=locale).model_dump())
        return {"visit": visit.model_dump(), "after_visit_drafts": drafts}


@lru_cache(maxsize=1)
def get_telehealth_service() -> TelehealthService:
    return TelehealthService()


def clear_telehealth_service_cache() -> None:
    get_telehealth_service.cache_clear()
