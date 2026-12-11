"""Local visit audio transcription — faster-whisper stays on-host; audio retention defaults to zero."""

from __future__ import annotations

import hashlib
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Protocol
from uuid import uuid4

from src.medical.platform_hooks import append_audit, has_consent
from src.medical.telehealth.models import TranscriptSpan, VisitTranscript, utc_now_iso
from src.medical.telehealth.errors import RecordingConsentError
from src.medical.telehealth.store import TelehealthStore

_DEFAULT_RETENTION_SECONDS = 0


class Transcriber(Protocol):
    """Pluggable ASR — production uses faster-whisper; pytest uses FakeTranscriber."""

    def transcribe(
        self,
        audio_path: Path,
        *,
        language: Optional[str] = None,
        speaker_labels: bool = False,
    ) -> tuple[str, list[TranscriptSpan]]:
        ...


@dataclass(frozen=True)
class TranscriptionResult:
    transcript: VisitTranscript
    audio_path_deleted: bool


class FakeTranscriber:
    """Deterministic spans for unit tests — no model weights or network."""

    def transcribe(
        self,
        audio_path: Path,
        *,
        language: Optional[str] = None,
        speaker_labels: bool = False,
    ) -> tuple[str, list[TranscriptSpan]]:
        digest = hashlib.sha256(audio_path.read_bytes()).hexdigest()[:8]
        speaker_a = "clinician" if speaker_labels else None
        speaker_b = "patient" if speaker_labels else None
        spans = [
            TranscriptSpan(
                span_id=f"span-{digest}-0",
                start_ms=0,
                end_ms=1200,
                text=f"Synthetic chief complaint fragment {digest}.",
                speaker=speaker_a,
            ),
            TranscriptSpan(
                span_id=f"span-{digest}-1",
                start_ms=1200,
                end_ms=2800,
                text="Patient reports improved sleep on current regimen.",
                speaker=speaker_b,
            ),
        ]
        full_text = " ".join(s.text for s in spans)
        return full_text, spans


class FasterWhisperTranscriber:
    """
    On-host ASR via faster-whisper (CPU or GPU). Audio bytes never leave the machine; suitable
    for edge/regional tiers inside the customer compliance boundary.
    """

    def __init__(
        self,
        *,
        model_size: Optional[str] = None,
        device: Optional[str] = None,
        compute_type: Optional[str] = None,
    ) -> None:
        self._model_size = model_size or os.environ.get("MEDX_WHISPER_MODEL_SIZE", "base")
        self._device = device or os.environ.get("MEDX_WHISPER_DEVICE", "cpu")
        self._compute_type = compute_type or os.environ.get("MEDX_WHISPER_COMPUTE_TYPE", "int8")

    def transcribe(
        self,
        audio_path: Path,
        *,
        language: Optional[str] = None,
        speaker_labels: bool = False,
    ) -> tuple[str, list[TranscriptSpan]]:
        try:
            from faster_whisper import WhisperModel  # type: ignore[import-untyped]
        except ImportError as exc:
            raise RuntimeError(
                "faster_whisper_not_installed: pip install faster-whisper on hosts that capture visit audio"
            ) from exc

        model = WhisperModel(self._model_size, device=self._device, compute_type=self._compute_type)
        segments, _info = model.transcribe(str(audio_path), language=language, vad_filter=True)
        spans: list[TranscriptSpan] = []
        for idx, segment in enumerate(segments):
            start_ms = int(segment.start * 1000)
            end_ms = int(segment.end * 1000)
            text = (segment.text or "").strip()
            if not text:
                continue
            speaker = f"speaker_{idx % 2}" if speaker_labels else None
            spans.append(
                TranscriptSpan(
                    span_id=f"fw-{idx:04d}",
                    start_ms=start_ms,
                    end_ms=end_ms,
                    text=text,
                    speaker=speaker,
                )
            )
        full_text = " ".join(s.text for s in spans)
        return full_text, spans


def get_transcriber() -> Transcriber:
    if os.environ.get("MEDX_AMBIENT_FAKE_TRANSCRIBER", "").lower() in {"1", "true", "yes"}:
        return FakeTranscriber()
    if os.environ.get("MEDX_WHISPER_ENABLED", "").lower() in {"1", "true", "yes"}:
        return FasterWhisperTranscriber()
    return FakeTranscriber()


def _audio_staging_dir() -> Path:
    base = Path(os.environ.get("S3M_MEDX_TELEHEALTH_AUDIO_DIR", "data/medical/telehealth/audio"))
    base.mkdir(parents=True, exist_ok=True)
    return base


class TranscriptionService:
    def __init__(self, store: TelehealthStore, transcriber: Optional[Transcriber] = None) -> None:
        self._store = store
        self._transcriber = transcriber or get_transcriber()

    def transcribe_visit_audio(
        self,
        visit_id: str,
        audio_bytes: bytes,
        *,
        tenant_id: str,
        patient_id: str,
        retention_seconds: int = _DEFAULT_RETENTION_SECONDS,
        speaker_labels: bool = False,
        language: Optional[str] = None,
    ) -> TranscriptionResult:
        if not audio_bytes:
            raise ValueError("audio_empty")
        if not has_consent(tenant_id=tenant_id, subject_id=patient_id, category="recording", purpose="treatment"):
            raise RecordingConsentError("consent_required:recording:treatment")

        visit = self._store.get_visit(visit_id)
        if visit is None:
            raise ValueError("visit_not_found")

        suffix = ".wav"
        audio_deleted = False
        if retention_seconds > 0:
            dest = _audio_staging_dir() / f"{visit_id}-{uuid4().hex[:8]}{suffix}"
            dest.write_bytes(audio_bytes)
            audio_path = dest
            audio_retained = True
        else:
            with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
                tmp.write(audio_bytes)
                audio_path = Path(tmp.name)
            audio_retained = False

        try:
            full_text, spans = self._transcriber.transcribe(
                audio_path, language=language, speaker_labels=speaker_labels
            )
        finally:
            if retention_seconds <= 0 and audio_path.is_file():
                audio_path.unlink(missing_ok=True)
                audio_deleted = True
                self._store.clear_audio_path(visit_id)

        if retention_seconds > 0:
            self._store.save_audio_path(visit_id, str(audio_path), retention_seconds=retention_seconds)
        else:
            append_audit(
                "telehealth",
                "ambient_audio_deleted",
                {"visit_id": visit_id, "retention_seconds": retention_seconds},
            )

        transcript = VisitTranscript(
            visit_id=visit_id,
            full_text=full_text,
            spans=spans,
            created_at=utc_now_iso(),
            audio_retained=audio_retained,
            audio_deleted_at=utc_now_iso() if audio_deleted else None,
        )
        self._store.save_transcript(transcript)
        append_audit(
            "telehealth",
            "visit_transcript_created",
            {"visit_id": visit_id, "span_count": len(spans), "audio_retained": audio_retained},
        )
        return TranscriptionResult(transcript=transcript, audio_path_deleted=audio_deleted)

    def purge_retained_audio(self, visit_id: str) -> bool:
        """Operator hook — delete staged audio when retention window expires."""
        path = self._store.get_audio_path(visit_id)
        if not path:
            return False
        p = Path(path)
        if p.is_file():
            p.unlink(missing_ok=True)
        self._store.clear_audio_path(visit_id)
        append_audit("telehealth", "ambient_audio_deleted", {"visit_id": visit_id, "reason": "retention_expired"})
        return True
