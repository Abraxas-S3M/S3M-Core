"""Genomic evidence orchestration — timeline, report cards, exports with grant filtering."""

from __future__ import annotations

import json
import uuid
from functools import lru_cache
from typing import Any, Dict, List, Optional

from src.medical.genomic.authz import GENOMIC_REVIEW_PURPOSE, assert_genomic_review_access, filter_source_ids
from src.medical.genomic.citations import resolve_citations
from src.medical.genomic.intake import load_fixture_catalog, load_fixture_file, parse_fixture_document
from src.medical.genomic.models import (
    UNREPORTED_FIELD,
    UNKNOWN_FIELD,
    AssertionLayer,
    ClinicianReviewRecord,
    StatementCitation,
)
from src.medical.genomic.store import GenomicEvidenceStore, _payload_from_row, migrate_genomic_schema
from src.medical.handoff.specialist_producer import CitationEdge, SourceAnchor
from src.medical.workflow.principal import MedxWorkflowPrincipal


def _display_field(value: Any) -> str:
    if value is None:
        return UNREPORTED_FIELD
    text = str(value).strip()
    return text if text else UNREPORTED_FIELD


class GenomicEvidenceService:
    def __init__(self, store: Optional[GenomicEvidenceStore] = None) -> None:
        self._store = store or GenomicEvidenceStore()

    @property
    def store(self) -> GenomicEvidenceStore:
        return self._store

    def intake_fixture_document(
        self,
        principal: MedxWorkflowPrincipal,
        doc: Dict[str, Any],
        *,
        purpose: str = GENOMIC_REVIEW_PURPOSE,
    ) -> Dict[str, Any]:
        payload = parse_fixture_document(doc)
        assert_genomic_review_access(
            principal, patient_id=payload.patient_id, source_id=payload.source_id, purpose=purpose
        )
        from src.medical.workflow.capabilities import MedxCapability

        if not principal.has_capability(MedxCapability.IMPORT):
            raise PermissionError("medx:import required for genomic intake")
        migrate_genomic_schema(self.store.conn)
        return self._store.intake_report(payload)

    def intake_fixture_path(
        self, principal: MedxWorkflowPrincipal, path: str, *, purpose: str = GENOMIC_REVIEW_PURPOSE
    ) -> Dict[str, Any]:
        payload = load_fixture_file(path)
        assert_genomic_review_access(
            principal, patient_id=payload.patient_id, source_id=payload.source_id, purpose=purpose
        )
        from src.medical.workflow.capabilities import MedxCapability

        if not principal.has_capability(MedxCapability.IMPORT):
            raise PermissionError("medx:import required for genomic intake")
        return self._store.intake_report(payload)

    def seed_catalog(
        self, principal: MedxWorkflowPrincipal, *, purpose: str = GENOMIC_REVIEW_PURPOSE
    ) -> List[Dict[str, Any]]:
        results: List[Dict[str, Any]] = []
        for payload in load_fixture_catalog():
            if not principal.allows_patient(payload.patient_id):
                continue
            if not principal.allows_source(payload.source_id):
                continue
            from src.medical.workflow.capabilities import MedxCapability

            if not principal.has_capability(MedxCapability.IMPORT):
                break
            results.append(self._store.intake_report(payload))
        return results

    def timeline(
        self,
        principal: MedxWorkflowPrincipal,
        patient_id: str,
        *,
        purpose: str = GENOMIC_REVIEW_PURPOSE,
        learned_before: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        rows = self._store.list_patient_revisions(patient_id, learned_before=learned_before)
        entries: List[Dict[str, Any]] = []
        for row in rows:
            source_id = str(row["source_id"])
            if not principal.allows_patient(patient_id):
                raise PermissionError("patient_grant_denied")
            if not principal.allows_source(source_id):
                continue
            assert_genomic_review_access(principal, patient_id=patient_id, source_id=source_id, purpose=purpose)
            storage = _payload_from_row(row)
            entries.append(
                {
                    "kind": "germline_lab_report",
                    "revision_id": row["revision_id"],
                    "report_id": row["report_id"],
                    "source_id": source_id,
                    "upstream_version": row["upstream_version"],
                    "learned_at": row["learned_at"],
                    "medx_recorded_at": row["medx_recorded_at"],
                    "amended": bool(row["amended"]),
                    "superseded_by": row["superseded_by_revision_id"],
                    "variant_reported_id": _display_field((storage.get("variant") or {}).get("reported_variant_id")),
                }
            )
        return entries

    def report_card(
        self,
        principal: MedxWorkflowPrincipal,
        *,
        revision_id: str,
        purpose: str = GENOMIC_REVIEW_PURPOSE,
        as_of_learned_at: Optional[str] = None,
    ) -> Dict[str, Any]:
        row = self._store.get_revision(revision_id)
        patient_id = str(row["patient_id"])
        source_id = str(row["source_id"])
        assert_genomic_review_access(principal, patient_id=patient_id, source_id=source_id, purpose=purpose)

        if as_of_learned_at and str(row["learned_at"]) > as_of_learned_at:
            raise KeyError("revision_not_yet_learned_at_snapshot")

        storage = _payload_from_row(row)
        variant = storage.get("variant") or {}
        lab = storage.get("lab_interpretation") or {}
        cites = tuple(StatementCitation.from_dict(c) for c in (lab.get("citations") or []))
        resolved = resolve_citations(storage, list(cites))

        classifications: List[Dict[str, Any]] = []
        for crow in self._store.list_classifications_for_revision(revision_id):
            if as_of_learned_at and str(crow["learned_at"]) > as_of_learned_at:
                continue
            classifications.append(
                {
                    "assertion_id": crow["assertion_id"],
                    "layer": crow["layer"],
                    "classification": crow["classification"],
                    "summary": crow["summary"],
                    "learned_at": crow["learned_at"],
                    "medx_recorded_at": crow["medx_recorded_at"],
                    "citations": json.loads(crow["citations_json"] or "[]"),
                }
            )

        clinician_reviews = self._store.list_clinician_reviews(revision_id)
        reviews_out = [
            {
                "layer": AssertionLayer.CLINICIAN_REVIEW.value,
                "review_id": r["review_id"],
                "reviewer_id": r["reviewer_id"],
                "recorded_at": r["recorded_at"],
                "summary": r["summary"],
            }
            for r in clinician_reviews
            if not as_of_learned_at or str(r["recorded_at"]) <= as_of_learned_at
        ]

        predecessor_payload: Optional[Dict[str, Any]] = None
        pred_id = row["predecessor_revision_id"]
        if pred_id:
            pred_row = self._store.get_revision(str(pred_id))
            predecessor_payload = {
                "revision_id": pred_id,
                "upstream_version": pred_row["upstream_version"],
                "learned_at": pred_row["learned_at"],
            }

        return {
            "card_type": "source_linked_germline_report",
            "revision_id": revision_id,
            "patient_id": patient_id,
            "source_id": source_id,
            "source_namespace": row["source_namespace"],
            "report_id": row["report_id"],
            "upstream_version": row["upstream_version"],
            "learned_at": row["learned_at"],
            "medx_recorded_at": row["medx_recorded_at"],
            "fields": {
                "original_report_text": storage.get("original_report_text"),
                "variant_reported_id": _display_field(variant.get("reported_variant_id")),
                "reference_assembly": _display_field(variant.get("reference_assembly")),
                "transcript_id": _display_field(variant.get("transcript_id")),
                "namespace": _display_field(variant.get("namespace")),
                "limitations": _display_field(storage.get("limitations")),
            },
            "lab_interpretation": {
                "layer": AssertionLayer.LAB_INTERPRETATION.value,
                "classification": lab.get("classification", UNKNOWN_FIELD),
                "summary": lab.get("summary", ""),
                "resolved_citations": resolved,
            },
            "source_assertions": classifications,
            "clinician_reviews": reviews_out,
            "predecessor": predecessor_payload,
            "historical_snapshot": as_of_learned_at,
            "fhir_binding": storage.get("fhir_binding") or {},
        }

    def source_anchors_for_revision(
        self, principal: MedxWorkflowPrincipal, revision_id: str, *, tenant_id: str
    ) -> List[Dict[str, Any]]:
        row = self._store.get_revision(revision_id)
        assert_genomic_review_access(
            principal, patient_id=str(row["patient_id"]), source_id=str(row["source_id"])
        )
        storage = _payload_from_row(row)
        import hashlib

        digest = hashlib.sha256(json.dumps(storage, sort_keys=True).encode()).hexdigest()
        anchor = SourceAnchor(
            tenant_id=tenant_id,
            source_id=str(row["source_id"]),
            opaque_revision=str(row["upstream_version"]),
            content_sha256=digest,
            resource_type="SyntheticGermlineReport",
            resource_id=str(row["report_id"]),
            path="/original_report_text",
        )
        return [anchor.to_dict()]

    def citation_edges(self, principal: MedxWorkflowPrincipal, revision_id: str) -> List[Dict[str, Any]]:
        card = self.report_card(principal, revision_id=revision_id)
        edges: List[Dict[str, Any]] = []
        for idx, cite in enumerate(card["lab_interpretation"]["resolved_citations"]):
            if not cite.get("valid"):
                continue
            locator = cite.get("locator") or {}
            path = f"/original_report_text#unicode_codepoint={locator.get('start')}:{locator.get('end')}"
            edges.append(
                CitationEdge(
                    edge_type="supports",
                    from_finding_external_id=f"lab_interp:{revision_id}",
                    to_anchor_path=path,
                ).to_dict()
            )
        return edges

    def audit_summary(
        self, principal: MedxWorkflowPrincipal, patient_id: str, *, purpose: str = GENOMIC_REVIEW_PURPOSE
    ) -> Dict[str, Any]:
        timeline = self.timeline(principal, patient_id, purpose=purpose)
        unresolved = self._store.list_unresolved(patient_id)
        visible_unresolved = [u.to_dict() for u in unresolved if principal.allows_source(u.source_id)]
        source_ids = filter_source_ids({t["source_id"] for t in timeline}, principal)
        return {
            "patient_id": patient_id,
            "purpose": purpose,
            "report_count": len(timeline),
            "visible_sources": source_ids,
            "unresolved_variant_count": len(visible_unresolved),
            "unresolved": visible_unresolved,
            "actor_id": principal.actor_id,
        }

    def export_bundle(
        self, principal: MedxWorkflowPrincipal, patient_id: str, *, purpose: str = GENOMIC_REVIEW_PURPOSE
    ) -> Dict[str, Any]:
        cards: List[Dict[str, Any]] = []
        for entry in self.timeline(principal, patient_id, purpose=purpose):
            cards.append(self.report_card(principal, revision_id=entry["revision_id"], purpose=purpose))
        return {
            "export_type": "medx_germline_evidence_v1",
            "patient_id": patient_id,
            "purpose": purpose,
            "reports": cards,
            "audit": self.audit_summary(principal, patient_id, purpose=purpose),
        }

    def record_clinician_review(
        self,
        principal: MedxWorkflowPrincipal,
        *,
        revision_id: str,
        summary: str,
        citations: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        from src.medical.workflow.capabilities import MedxCapability

        if not principal.has_capability(MedxCapability.REVIEW):
            raise PermissionError("medx:review required")
        row = self._store.get_revision(revision_id)
        patient_id = str(row["patient_id"])
        assert_genomic_review_access(principal, patient_id=patient_id, source_id=str(row["source_id"]))
        cite_objs = tuple(StatementCitation.from_dict(c) for c in (citations or []))
        from datetime import datetime, timezone

        record = ClinicianReviewRecord(
            review_id=str(uuid.uuid4()),
            report_revision_id=revision_id,
            patient_id=patient_id,
            reviewer_id=principal.actor_id,
            recorded_at=datetime.now(timezone.utc).isoformat(),
            summary=summary,
            citations=cite_objs,
        )
        self._store.record_clinician_review(record)
        return record.to_dict()


@lru_cache(maxsize=1)
def get_genomic_evidence_service() -> GenomicEvidenceService:
    return GenomicEvidenceService()