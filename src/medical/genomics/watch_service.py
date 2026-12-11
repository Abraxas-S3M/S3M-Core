"""Ingest curated releases and run versioned reinterpretation comparisons."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from src.medical.genomics.comparison_engine import (
    ComparisonContext,
    compare_release,
)
from src.medical.genomics.comparison_policy import GenomicsComparisonPolicy, WatchOutcomeKind
from src.medical.genomics.evidence_foundation.fixtures import load_release_fixture
from src.medical.genomics.evidence_foundation.models import CuratedEvidenceRelease, LabVariantInterpretation
from src.medical.genomics.evidence_history import LivingGenomeEvidenceHistory, attach_to_watch_ingest
from src.medical.genomics.review_bridge import GenomicsReviewBridge
from src.medical.genomics import store as genomics_store
from src.medical.workflow.db import get_medx_workflow_connection


def _utc_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


class GenomicReinterpretationWatchService:
    def __init__(
        self,
        policy: Optional[GenomicsComparisonPolicy] = None,
    ) -> None:
        self._policy = policy or GenomicsComparisonPolicy.load()
        self._bridge = GenomicsReviewBridge(self._policy)
        self._evidence_history = LivingGenomeEvidenceHistory()

    def _lab_index(self, conn) -> Dict[str, LabVariantInterpretation]:
        raw = genomics_store.fetch_lab_findings(conn)
        out: Dict[str, LabVariantInterpretation] = {}
        for fid, row in raw.items():
            out[fid] = LabVariantInterpretation(
                lab_finding_id=fid,
                patient_id=str(row["patient_id"]),
                lab_report_record_id=str(row["lab_report_record_id"]),
                variant_key=str(row["variant_key"]),
                gene_symbol=str(row["gene_symbol"]),
                lab_classification=str(row["lab_classification"]),
                lab_report_excerpt=str(row["lab_report_excerpt"]),
                reported_at=str(row["reported_at"]),
                source_system=str(row["source_system"]),
            )
        return out

    def _prior_state(self, conn, variant_key: str) -> ComparisonContext:
        row = conn.execute(
            """
            SELECT o.payload_json, r.source_id, r.release_version, r.content_digest_sha256
            FROM medx_genomics_watch_outcome o
            JOIN medx_genomics_release_receipt r ON r.receipt_id = o.receipt_id
            WHERE o.variant_key = ?
            ORDER BY r.effective_date DESC, r.receipt_date DESC
            LIMIT 1
            """,
            (variant_key,),
        ).fetchone()
        if not row:
            return ComparisonContext(None, None, None)
        payload = json.loads(row["payload_json"] or "{}")
        curated = payload.get("new_assertion_classification") or payload.get("curated_classification")
        return ComparisonContext(
            prior_curated_classification=curated,
            prior_release_version=f"{row['source_id']}@{row['release_version']}",
            prior_content_digest=str(row["content_digest_sha256"] or ""),
        )

    def _dedup_key(self, comparison) -> str:
        # Clinical review dedup ignores receipt noise (late/redundant delivery).
        version_tail = ""
        if comparison.current_evidence_version and "@" in comparison.current_evidence_version:
            version_tail = comparison.current_evidence_version.split("@", 1)[1]
        parts = [
            comparison.patient_id or "none",
            comparison.lab_finding_id or "none",
            comparison.outcome_kind.value,
            comparison.rule_id,
            comparison.new_assertion_classification or "",
            version_tail,
        ]
        return "|".join(str(p) for p in parts)

    def ingest_release_fixture(self, fixture_name: str) -> Dict[str, Any]:
        release = load_release_fixture(fixture_name)
        return self.ingest_release(release)

    def ingest_release(self, release: CuratedEvidenceRelease) -> Dict[str, Any]:
        genomics_store.ensure_genomics_schema()
        conn = get_medx_workflow_connection()
        existing = genomics_store.get_receipt_by_triplet(
            conn,
            source_id=release.source.source_id,
            release_version=release.source.release_version,
            content_digest=release.source.content_digest_sha256,
        )
        if existing:
            return {
                "status": "duplicate_receipt",
                "receipt_id": existing["receipt_id"],
                "comparisons": [],
                "review_items_created": [],
                "mapping_reviews": [],
            }

        receipt_id = genomics_store.insert_receipt(
            conn,
            {
                "source_id": release.source.source_id,
                "release_version": release.source.release_version,
                "content_digest_sha256": release.source.content_digest_sha256,
                "effective_date": release.source.effective_date,
                "receipt_date": release.receipt_date,
                "fixture_path": release.fixture_path,
                "fixture_bytes_sha256": release.fixture_bytes_sha256,
                "payload_json": json.dumps(
                    {
                        "synthetic_label": release.synthetic_label,
                        "release_kind": release.source.release_kind,
                    },
                    sort_keys=True,
                ),
                "ingested_at": _utc_iso(),
            },
        )

        lab_by_finding = self._lab_index(conn)
        prior: Dict[str, ComparisonContext] = {
            key: self._prior_state(conn, key) for key in {a.variant_key for a in release.assertions}
        }
        comparisons = compare_release(
            policy=self._policy,
            release=release,
            lab_by_finding=lab_by_finding,
            prior_state=prior,
        )

        review_created: List[Dict[str, Any]] = []
        mapping_reviews: List[Dict[str, Any]] = []
        outcomes: List[Dict[str, Any]] = []
        now = _utc_iso()

        for comp in comparisons:
            dedup_key = self._dedup_key(comp)
            if genomics_store.dedup_exists(conn, dedup_key):
                continue
            open_review_exists = bool(
                comp.creates_review_item
                and comp.patient_id
                and comp.lab_finding_id
                and conn.execute(
                    """
                    SELECT 1 FROM medx_genomics_review_item
                    WHERE patient_id = ? AND lab_finding_id = ? AND outcome_kind = ?
                      AND status IN ('open', 'acknowledged', 'deferred', 'clarification_requested')
                    LIMIT 1
                    """,
                    (comp.patient_id, comp.lab_finding_id, comp.outcome_kind.value),
                ).fetchone()
            )

            outcome_id = genomics_store.insert_outcome(
                conn,
                {
                    "receipt_id": receipt_id,
                    "variant_key": comp.variant_key,
                    "outcome_kind": comp.outcome_kind.value,
                    "rule_id": comp.rule_id,
                    "patient_id": comp.patient_id,
                    "lab_finding_id": comp.lab_finding_id,
                    "match_reason": comp.match_reason,
                    "what_changed": comp.what_changed,
                    "prior_evidence_version": comp.prior_evidence_version,
                    "current_evidence_version": comp.current_evidence_version,
                    "payload": {
                        "lab_classification": comp.lab_classification,
                        "new_assertion_classification": comp.new_assertion_classification,
                        "mapping_status": comp.mapping_status,
                    },
                    "created_at": now,
                },
            )
            outcomes.append({"outcome_id": outcome_id, "outcome_kind": comp.outcome_kind.value})

            review_item_id: Optional[str] = None
            if comp.outcome_kind == WatchOutcomeKind.AMBIGUOUS_MAPPING:
                mid = genomics_store.insert_mapping_review(
                    conn,
                    {
                        "receipt_id": receipt_id,
                        "variant_key": comp.variant_key,
                        "status": "pending_curator",
                        "payload": {
                            "match_reason": comp.match_reason,
                            "assert_patient_impact": False,
                        },
                        "created_at": now,
                    },
                )
                mapping_reviews.append({"mapping_review_id": mid, "variant_key": comp.variant_key})
            elif comp.creates_review_item and comp.patient_id and comp.lab_finding_id and not open_review_exists:
                existing_item = genomics_store.get_review_item_by_unique(
                    conn,
                    patient_id=comp.patient_id,
                    lab_finding_id=comp.lab_finding_id,
                    outcome_kind=comp.outcome_kind.value,
                    rule_id=comp.rule_id,
                    receipt_id=receipt_id,
                )
                if existing_item:
                    review_item_id = str(existing_item["review_item_id"])
                else:
                    lab_row = lab_by_finding.get(comp.lab_finding_id)
                    prior_review = None
                    if lab_row:
                        row = conn.execute(
                            """
                            SELECT review_id FROM medx_clinical_review
                            WHERE record_id = ? ORDER BY reviewed_at DESC LIMIT 1
                            """,
                            (lab_row.lab_report_record_id,),
                        ).fetchone()
                        prior_review = str(row["review_id"]) if row else None
                    created = self._bridge.materialize_review_item(
                        conn,
                        comparison=comp,
                        receipt_id=receipt_id,
                        lab_report_record_id=lab_row.lab_report_record_id if lab_row else "",
                        prior_review_id=prior_review,
                    )
                    review_item_id = created["review_item_id"]
                    review_created.append(created)

            genomics_store.insert_dedup(conn, dedup_key=dedup_key, outcome_id=outcome_id, review_item_id=review_item_id)

        reinterpretation_events = self._evidence_history.record_release(
            conn,
            release=release,
            receipt_id=receipt_id,
        )
        attach_to_watch_ingest(
            self,
            release=release,
            receipt_id=receipt_id,
            reinterpretation_events=reinterpretation_events,
        )

        conn.commit()
        return {
            "status": "ingested",
            "receipt_id": receipt_id,
            "policy_id": self._policy.policy_id,
            "policy_version": self._policy.policy_version,
            "comparisons": [self._comparison_dict(c) for c in comparisons],
            "outcomes": outcomes,
            "review_items_created": review_created,
            "mapping_reviews": mapping_reviews,
            "reinterpretation_events": [e.to_dict() for e in reinterpretation_events],
        }

    @staticmethod
    def _comparison_dict(comp) -> Dict[str, Any]:
        return {
            "outcome_kind": comp.outcome_kind.value,
            "rule_id": comp.rule_id,
            "variant_key": comp.variant_key,
            "patient_id": comp.patient_id,
            "lab_finding_id": comp.lab_finding_id,
            "match_reason": comp.match_reason,
            "what_changed": comp.what_changed,
            "prior_evidence_version": comp.prior_evidence_version,
            "current_evidence_version": comp.current_evidence_version,
            "creates_review_item": comp.creates_review_item,
        }
