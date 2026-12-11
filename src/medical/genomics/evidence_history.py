"""Per-VRS evidence classification history and reinterpretation events (MX-18)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence

from src.medical.genomics.evidence_foundation.models import CuratedEvidenceRelease, VariantAssertion
from src.medical.genomics.normalize import GenomeBuild, NormalizedVariantIdentity, normalize_variant
from src.medical.genomics import store as genomics_store
from src.medical.platform_hooks import append_audit


def _utc_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


@dataclass(frozen=True)
class ReinterpretationEvent:
    """Living-genome signal when curated classification moves for a stable VRS id."""

    event_id: str
    vrs_id: str
    canonical_hgvs: str
    transcript_id: str
    genome_build: str
    old_classification: Optional[str]
    new_classification: str
    evidence: tuple[Dict[str, str], ...]
    source_id: str
    release_version: str
    receipt_id: str
    variant_key: str
    review_required: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return {
            "variant": self.vrs_id,
            "canonical_hgvs": self.canonical_hgvs,
            "transcript_id": self.transcript_id,
            "genome_build": self.genome_build,
            "old": self.old_classification,
            "new": self.new_classification,
            "evidence": list(self.evidence),
            "review_required": self.review_required,
            "source_id": self.source_id,
            "release_version": self.release_version,
            "receipt_id": self.receipt_id,
            "variant_key": self.variant_key,
            "draft_label": "DRAFT — clinician review required",
        }


class LivingGenomeEvidenceHistory:
    """Tracks curated classifications keyed by VRS id; never mutates patient diagnoses."""

    def __init__(self, *, default_genome_build: GenomeBuild = GenomeBuild.GRCH38) -> None:
        self._default_build = default_genome_build

    def _normalize_assertion(self, assertion: VariantAssertion) -> NormalizedVariantIdentity:
        transcript_hint = assertion.variant_key.split(":", 1)[0] if ":" in assertion.variant_key else None
        return normalize_variant(
            assertion.variant_key,
            genome_build=self._default_build,
            transcript_id=transcript_hint,
        )

    def record_release(
        self,
        conn,
        *,
        release: CuratedEvidenceRelease,
        receipt_id: str,
    ) -> List[ReinterpretationEvent]:
        genomics_store.ensure_genomics_schema(conn)
        events: List[ReinterpretationEvent] = []
        now = _utc_iso()

        for assertion in release.assertions:
            if assertion.withdrawn:
                continue
            try:
                identity = self._normalize_assertion(assertion)
            except ValueError:
                continue

            genomics_store.upsert_vrs_identity(
                conn,
                {
                    "vrs_id": identity.vrs_id,
                    "canonical_hgvs": identity.canonical_hgvs,
                    "transcript_id": identity.transcript_id,
                    "genome_build": identity.genome_build.value,
                    "liftover_json": json.dumps(identity.liftover.to_dict()) if identity.liftover else None,
                    "normalize_backend": identity.normalize_backend,
                    "updated_at": now,
                },
            )

            prior = genomics_store.latest_classification_for_vrs(conn, identity.vrs_id)
            old_classification = prior["classification"] if prior else None
            if old_classification == assertion.classification:
                genomics_store.insert_classification_snapshot(
                    conn,
                    {
                        "vrs_id": identity.vrs_id,
                        "classification": assertion.classification,
                        "source_id": release.source.source_id,
                        "release_version": release.source.release_version,
                        "receipt_id": receipt_id,
                        "variant_key": assertion.variant_key,
                        "recorded_at": now,
                    },
                )
                continue

            evidence = tuple(
                {"ref_id": ref.ref_id, "citation": ref.citation} for ref in assertion.references
            )
            event = ReinterpretationEvent(
                event_id=genomics_store.next_reinterpretation_event_id(),
                vrs_id=identity.vrs_id,
                canonical_hgvs=identity.canonical_hgvs,
                transcript_id=identity.transcript_id,
                genome_build=identity.genome_build.value,
                old_classification=old_classification,
                new_classification=assertion.classification,
                evidence=evidence,
                source_id=release.source.source_id,
                release_version=release.source.release_version,
                receipt_id=receipt_id,
                variant_key=assertion.variant_key,
                review_required=True,
            )
            if genomics_store.reinterpretation_event_exists(
                conn,
                vrs_id=identity.vrs_id,
                new_classification=assertion.classification,
                release_version=release.source.release_version,
            ):
                continue

            genomics_store.insert_reinterpretation_event(conn, event.to_dict(), event_id=event.event_id, recorded_at=now)
            genomics_store.insert_classification_snapshot(
                conn,
                {
                    "vrs_id": identity.vrs_id,
                    "classification": assertion.classification,
                    "source_id": release.source.source_id,
                    "release_version": release.source.release_version,
                    "receipt_id": receipt_id,
                    "variant_key": assertion.variant_key,
                    "recorded_at": now,
                },
            )
            events.append(event)
            append_audit(
                "genomics",
                "vrs_reinterpretation_detected",
                {
                    "vrs_id": identity.vrs_id,
                    "old": old_classification,
                    "new": assertion.classification,
                    "review_required": True,
                    "patient_impact_deferred": True,
                },
            )

        return events

    @staticmethod
    def events_for_receipt(conn, receipt_id: str) -> List[Dict[str, Any]]:
        return genomics_store.list_reinterpretation_events_for_receipt(conn, receipt_id)


def attach_to_watch_ingest(
    watch_service: Any,
    *,
    release: CuratedEvidenceRelease,
    receipt_id: str,
    reinterpretation_events: Sequence[ReinterpretationEvent],
) -> None:
    """Bridge reinterpretation events into the existing watch service envelope (no auto diagnosis)."""
    del watch_service
    if not reinterpretation_events:
        return
    append_audit(
        "genomics",
        "living_genome_refresh",
        {
            "receipt_id": receipt_id,
            "release_version": release.source.release_version,
            "reinterpretation_count": len(reinterpretation_events),
            "review_required": True,
        },
    )
