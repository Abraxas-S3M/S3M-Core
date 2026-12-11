"""MX-30 ambient documentation — local transcription, citations, consent, and audio retention."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Generator

import pytest
from fastapi.testclient import TestClient

from src.medical.platform_hooks import clear_i18n_cache, grant_consent
from src.medical.telehealth.errors import RecordingConsentError
from src.medical.telehealth.models import CitedStatement, SoapSection, VisitStatus, VisitType
from src.medical.telehealth.note_draft import (
    VisitNoteDraftService,
    _filter_sections,
    validate_citations,
)
from src.medical.telehealth.service import TelehealthService, clear_telehealth_service_cache
from src.medical.telehealth.store import TelehealthStore
from src.medical.telehealth.transcription import FakeTranscriber, TranscriptionService
from src.medical.telehealth.visits import VisitManager
from src.medical.workflow.demo_app import create_medx_demo_app


@pytest.fixture()
def ambient_env(monkeypatch: pytest.MonkeyPatch) -> Generator[TelehealthService, None, None]:
    clear_telehealth_service_cache()
    clear_i18n_cache()
    with tempfile.TemporaryDirectory() as tmp:
        db = os.path.join(tmp, "telehealth.db")
        audit = os.path.join(tmp, "audit.db")
        consent = os.path.join(tmp, "consent.db")
        audio_dir = os.path.join(tmp, "audio")
        monkeypatch.setenv("S3M_MEDX_TELEHEALTH_DB", db)
        monkeypatch.setenv("S3M_MEDX_PLATFORM_AUDIT_DB", audit)
        monkeypatch.setenv("S3M_MEDX_CONSENT_DB", consent)
        monkeypatch.setenv("S3M_MEDX_TELEHEALTH_AUDIO_DIR", audio_dir)
        monkeypatch.setenv("MEDX_AMBIENT_FAKE_TRANSCRIBER", "1")
        clear_telehealth_service_cache()
        store = TelehealthStore(":memory:")
        svc = TelehealthService(store=store)
        svc._transcription = TranscriptionService(store, FakeTranscriber())  # noqa: SLF001
        yield svc
        clear_telehealth_service_cache()


def _seed_visit(svc: TelehealthService, *, tenant_id: str = "t1", patient_id: str = "p1") -> str:
    mgr = VisitManager(svc._store)  # noqa: SLF001
    visit = mgr.request_visit(
        tenant_id=tenant_id,
        patient_id=patient_id,
        clinician_id="c1",
        visit_type=VisitType.AUDIO_ONLY,
        pet_fact_refs=["pet-fact-ambient-1"],
    )
    mgr.transition(visit.visit_id, VisitStatus.SCHEDULED, scheduled_at=visit.created_at)
    return visit.visit_id


def test_ambient_requires_recording_consent(ambient_env: TelehealthService) -> None:
    visit_id = _seed_visit(ambient_env)
    with pytest.raises(RecordingConsentError):
        ambient_env.ambient_transcribe_and_draft(
            visit_id,
            b"synthetic-audio-bytes",
            tenant_id="t1",
            patient_id="p1",
        )


def test_transcript_citations_and_audio_deletion(ambient_env: TelehealthService) -> None:
    visit_id = _seed_visit(ambient_env)
    grant_consent(
        tenant_id="t1",
        subject_id="p1",
        category="recording",
        purpose="treatment",
        granted_by="p1",
    )
    result = ambient_env.ambient_transcribe_and_draft(
        visit_id,
        b"synthetic-audio-bytes",
        tenant_id="t1",
        patient_id="p1",
        retention_seconds=0,
    )
    assert result["audio_path_deleted"] is True
    assert ambient_env._store.get_audio_path(visit_id) is None  # noqa: SLF001

    transcript = ambient_env._store.get_transcript(visit_id)  # noqa: SLF001
    note = ambient_env._store.get_visit_note(visit_id)  # noqa: SLF001
    assert transcript is not None and note is not None
    assert note.label.startswith("DRAFT")
    assert validate_citations(note, transcript, {"pet-fact-ambient-1"})
    for section in note.sections:
        for stmt in section.statements:
            assert stmt.transcript_span_ids or stmt.evidence_fact_refs


def test_unsupported_statements_removed() -> None:
    allowed_spans = {"span-a"}
    allowed_facts: set[str] = set()
    sections = [
        SoapSection(
            section="subjective",
            statements=[
                CitedStatement(text="Supported", transcript_span_ids=["span-a"]),
                CitedStatement(text="Hallucinated", transcript_span_ids=["span-missing"]),
            ],
        )
    ]
    filtered = _filter_sections(sections, allowed_spans, allowed_facts)
    assert len(filtered) == 1
    assert len(filtered[0].statements) == 1
    assert filtered[0].statements[0].text == "Supported"


def test_clinician_edit_and_sign_off(ambient_env: TelehealthService) -> None:
    visit_id = _seed_visit(ambient_env)
    grant_consent(
        tenant_id="t1",
        subject_id="p1",
        category="recording",
        purpose="treatment",
        granted_by="p1",
    )
    ambient_env.ambient_transcribe_and_draft(
        visit_id,
        b"more-audio",
        tenant_id="t1",
        patient_id="p1",
    )
    notes = VisitNoteDraftService(ambient_env._store)  # noqa: SLF001
    edited = notes.apply_clinician_edits(visit_id, {"plan": "Clinician plan text (synthetic)."})
    assert edited.clinician_edits.get("plan")
    signed = notes.clinician_sign_off(visit_id, clinician_id="clinician-7")
    assert signed.clinician_signed_off
    assert signed.signed_off_by == "clinician-7"


def test_ambient_api_rejects_without_consent(ambient_env: TelehealthService, monkeypatch: pytest.MonkeyPatch) -> None:
    visit_id = _seed_visit(ambient_env)
    monkeypatch.setattr(
        "src.api.medical_telehealth_routes.get_telehealth_service",
        lambda: ambient_env,
    )
    app = create_medx_demo_app()
    client = TestClient(app)
    files = {"audio": ("clip.wav", b"bytes", "audio/wav")}
    response = client.post(
        f"/api/medx/workflow/telehealth/visits/{visit_id}/ambient/transcribe",
        params={"tenant_id": "t1", "patient_id": "p1"},
        files=files,
    )
    assert response.status_code == 403


def test_retained_audio_uses_staging_dir(ambient_env: TelehealthService) -> None:
    visit_id = _seed_visit(ambient_env)
    grant_consent(
        tenant_id="t1",
        subject_id="p1",
        category="recording",
        purpose="treatment",
        granted_by="p1",
    )
    ambient_env.ambient_transcribe_and_draft(
        visit_id,
        b"retained-audio",
        tenant_id="t1",
        patient_id="p1",
        retention_seconds=3600,
    )
    path = ambient_env._store.get_audio_path(visit_id)  # noqa: SLF001
    assert path is not None
    assert Path(path).is_file()
