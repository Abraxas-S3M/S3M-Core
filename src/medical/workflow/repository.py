"""Findings, evidence edges, and clinician review persistence."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import uuid
from typing import Any, Optional

from src.medical.pet.errors import MedxPetConflictError, MedxPetNotFoundError, MedxPetStaleWriteError
from src.medical.pet.store import PatientEvidenceStore
from src.medical.workflow.citation import verify_text_span_citation


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


_VALID_TRANSITIONS: dict[str, set[str]] = {
    "pending_review": {"accepted", "corrected", "deferred", "needs_more_evidence"},
    "draft": {"pending_review"},
}


class WorkflowRepository:
    def __init__(self, store: PatientEvidenceStore) -> None:
        self._store = store

    def create_finding_with_revision(
        self,
        *,
        tenant_id: str,
        patient_id: str,
        finding_id: str,
        finding_kind: str,
        claim_type: str,
        claim: dict[str, Any],
        producer_id: str,
        producer_version: str,
        scope: dict[str, Any],
        policy_version: str,
        lifecycle_state: str,
        edges: list[dict[str, Any]],
        supersedes_revision_id: Optional[str] = None,
    ) -> dict[str, Any]:
        conn = self._store.connection

        def _write() -> dict[str, Any]:
            with self._store.lock:
                self._store.ensure_patient(tenant_id=tenant_id, patient_id=patient_id)
                conn.execute(
                    """
                    INSERT OR IGNORE INTO findings (finding_id, tenant_id, patient_id, created_at, finding_kind)
                    VALUES (?, ?, ?, ?, ?);
                    """,
                    (finding_id, tenant_id, patient_id, _utc_now(), finding_kind),
                )
                row = conn.execute(
                    """
                    SELECT COALESCE(MAX(revision_number), 0) AS n FROM finding_revisions
                    WHERE tenant_id=? AND finding_id=?;
                    """,
                    (tenant_id, finding_id),
                ).fetchone()
                rev_num = int(row["n"]) + 1
                commit_seq = self._store._next_commit_seq(conn)
                revision_id = str(uuid.uuid4())
                conn.execute(
                    """
                    INSERT INTO finding_revisions (
                        revision_id, finding_id, tenant_id, patient_id, revision_number,
                        claim_type, claim_json, producer_id, producer_version, scope_json,
                        policy_version, lifecycle_state, created_at, commit_seq, supersedes_revision_id
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                    """,
                    (
                        revision_id,
                        finding_id,
                        tenant_id,
                        patient_id,
                        rev_num,
                        claim_type,
                        json.dumps(claim, ensure_ascii=True, sort_keys=True),
                        producer_id,
                        producer_version,
                        json.dumps(scope, ensure_ascii=True, sort_keys=True),
                        policy_version,
                        lifecycle_state,
                        _utc_now(),
                        commit_seq,
                        supersedes_revision_id,
                    ),
                )
                stored_edges: list[dict[str, Any]] = []
                for edge in edges:
                    ev_rev = str(edge["evidence_revision_id"])
                    ev_row = conn.execute(
                        "SELECT tenant_id, patient_id, payload_json FROM source_revisions WHERE revision_id=?;",
                        (ev_rev,),
                    ).fetchone()
                    if not ev_row:
                        raise MedxPetNotFoundError(f"evidence revision {ev_rev!r} not found")
                    if str(ev_row["tenant_id"]) != tenant_id:
                        raise MedxPetConflictError("cross-tenant evidence link denied")
                    if str(ev_row["patient_id"]) != patient_id:
                        raise MedxPetConflictError("evidence patient mismatch for finding")

                    locator = edge["locator"]
                    fingerprint = str(edge["verification_fingerprint"])
                    validation = {"valid": True, "code": "field_only", "message": "no text span"}
                    if locator.get("kind") == "text_span":
                        payload = json.loads(str(ev_row["payload_json"]))
                        validation = verify_text_span_citation(
                            payload,
                            passage_field=str(locator["passage_field"]),
                            start=int(locator["start"]),
                            end=int(locator["end"]),
                            claimed_fingerprint=fingerprint,
                        ).to_dict()
                        if not validation["valid"] and edge.get("require_valid_citation", True):
                            raise MedxPetConflictError(
                                f"citation invalid: {validation['code']}"
                            )

                    edge_id = str(uuid.uuid4())
                    conn.execute(
                        """
                        INSERT INTO finding_evidence_edges (
                            edge_id, finding_revision_id, tenant_id, evidence_revision_id,
                            relationship, locator_json, verification_fingerprint,
                            citation_valid, citation_validation_json
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
                        """,
                        (
                            edge_id,
                            revision_id,
                            tenant_id,
                            ev_rev,
                            str(edge["relationship"]),
                            json.dumps(locator, ensure_ascii=True, sort_keys=True),
                            fingerprint,
                            1 if validation.get("valid") else 0,
                            json.dumps(validation, ensure_ascii=True, sort_keys=True),
                        ),
                    )
                    stored_edges.append(
                        {
                            "edge_id": edge_id,
                            "relationship": edge["relationship"],
                            "evidence_revision_id": ev_rev,
                            "citation_validation": validation,
                        }
                    )
                conn.commit()
                return {
                    "finding_id": finding_id,
                    "revision_id": revision_id,
                    "revision_number": rev_num,
                    "commit_seq": commit_seq,
                    "edges": stored_edges,
                }

        return self._store._retry_write(_write)

    def get_finding_revision(self, *, tenant_id: str, revision_id: str) -> dict[str, Any]:
        row = self._store.connection.execute(
            "SELECT * FROM finding_revisions WHERE revision_id=? AND tenant_id=?;",
            (revision_id, tenant_id),
        ).fetchone()
        if not row:
            raise MedxPetNotFoundError(f"finding revision {revision_id!r} not found")
        edges = self._store.connection.execute(
            """
            SELECT edge_id, evidence_revision_id, relationship, locator_json,
                   verification_fingerprint, citation_validation_json
            FROM finding_evidence_edges WHERE finding_revision_id=?;
            """,
            (revision_id,),
        ).fetchall()
        return {
            "finding_id": str(row["finding_id"]),
            "revision_id": str(row["revision_id"]),
            "revision_number": int(row["revision_number"]),
            "tenant_id": str(row["tenant_id"]),
            "patient_id": str(row["patient_id"]),
            "claim_type": str(row["claim_type"]),
            "claim": json.loads(str(row["claim_json"])),
            "producer_id": str(row["producer_id"]),
            "producer_version": str(row["producer_version"]),
            "scope": json.loads(str(row["scope_json"])),
            "policy_version": str(row["policy_version"]),
            "lifecycle_state": str(row["lifecycle_state"]),
            "commit_seq": int(row["commit_seq"]),
            "edges": [
                {
                    "edge_id": str(e["edge_id"]),
                    "evidence_revision_id": str(e["evidence_revision_id"]),
                    "relationship": str(e["relationship"]),
                    "locator": json.loads(str(e["locator_json"])),
                    "verification_fingerprint": str(e["verification_fingerprint"]),
                    "citation_validation": json.loads(str(e["citation_validation_json"])),
                }
                for e in edges
            ],
        }

    def latest_finding_revision(self, *, tenant_id: str, finding_id: str) -> dict[str, Any]:
        row = self._store.connection.execute(
            """
            SELECT revision_id FROM finding_revisions
            WHERE tenant_id=? AND finding_id=?
            ORDER BY revision_number DESC LIMIT 1;
            """,
            (tenant_id, finding_id),
        ).fetchone()
        if not row:
            raise MedxPetNotFoundError(f"finding {finding_id!r} not found")
        return self.get_finding_revision(tenant_id=tenant_id, revision_id=str(row["revision_id"]))

    def list_findings(self, *, tenant_id: str, patient_id: str) -> list[dict[str, Any]]:
        rows = self._store.connection.execute(
            """
            SELECT f.finding_id, f.finding_kind, fr.revision_id, fr.revision_number,
                   fr.lifecycle_state, fr.claim_type, fr.commit_seq
            FROM findings f
            JOIN finding_revisions fr ON fr.finding_id = f.finding_id AND fr.tenant_id = f.tenant_id
            WHERE f.tenant_id=? AND f.patient_id=?
            AND fr.revision_number = (
                SELECT MAX(fr2.revision_number) FROM finding_revisions fr2
                WHERE fr2.tenant_id=f.tenant_id AND fr2.finding_id=f.finding_id
            )
            ORDER BY fr.commit_seq DESC;
            """,
            (tenant_id, patient_id),
        ).fetchall()
        return [
            {
                "finding_id": str(r["finding_id"]),
                "finding_kind": str(r["finding_kind"]),
                "latest_revision_id": str(r["revision_id"]),
                "revision_number": int(r["revision_number"]),
                "lifecycle_state": str(r["lifecycle_state"]),
                "claim_type": str(r["claim_type"]),
                "commit_seq": int(r["commit_seq"]),
            }
            for r in rows
        ]

    def append_review(
        self,
        *,
        tenant_id: str,
        finding_id: str,
        expected_revision_id: str,
        actor_id: str,
        decision: str,
        reason: Optional[str],
        evidence_viewed: list[str],
    ) -> dict[str, Any]:
        allowed = {"accepted", "corrected", "deferred", "needs_more_evidence"}
        if decision not in allowed:
            raise MedxPetConflictError(f"invalid review decision {decision!r}")

        def _write() -> dict[str, Any]:
            with self._store.lock:
                conn = self._store.connection
                latest = self.latest_finding_revision(tenant_id=tenant_id, finding_id=finding_id)
                if latest["revision_id"] != expected_revision_id:
                    raise MedxPetStaleWriteError(
                        f"finding revision stale: expected {expected_revision_id}, current {latest['revision_id']}"
                    )
                state = str(latest["lifecycle_state"])
                if state not in _VALID_TRANSITIONS or decision not in _VALID_TRANSITIONS.get(state, set()):
                    if not (state == "pending_review" and decision in _VALID_TRANSITIONS["pending_review"]):
                        raise MedxPetConflictError(f"transition {state!r} -> {decision!r} not allowed")

                commit_seq = self._store._next_commit_seq(conn)
                review_id = str(uuid.uuid4())
                conn.execute(
                    """
                    INSERT INTO clinician_reviews (
                        review_id, tenant_id, finding_id, finding_revision_id, actor_id,
                        decision, reason, evidence_viewed_json, reviewed_at, commit_seq
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                    """,
                    (
                        review_id,
                        tenant_id,
                        finding_id,
                        expected_revision_id,
                        actor_id,
                        decision,
                        reason,
                        json.dumps(evidence_viewed, ensure_ascii=True),
                        _utc_now(),
                        commit_seq,
                    ),
                )
                new_revision: Optional[dict[str, Any]] = None
                if decision == "accepted":
                    conn.execute(
                        "UPDATE finding_revisions SET lifecycle_state='accepted' WHERE revision_id=?;",
                        (expected_revision_id,),
                    )
                elif decision in ("deferred", "needs_more_evidence"):
                    conn.execute(
                        "UPDATE finding_revisions SET lifecycle_state=? WHERE revision_id=?;",
                        (decision, expected_revision_id),
                    )
                elif decision == "corrected":
                    row = conn.execute(
                        """
                        SELECT COALESCE(MAX(revision_number), 0) AS n FROM finding_revisions
                        WHERE tenant_id=? AND finding_id=?;
                        """,
                        (tenant_id, finding_id),
                    ).fetchone()
                    rev_num = int(row["n"]) + 1
                    new_rev_id = str(uuid.uuid4())
                    new_commit = self._store._next_commit_seq(conn)
                    conn.execute(
                        """
                        INSERT INTO finding_revisions (
                            revision_id, finding_id, tenant_id, patient_id, revision_number,
                            claim_type, claim_json, producer_id, producer_version, scope_json,
                            policy_version, lifecycle_state, created_at, commit_seq, supersedes_revision_id
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                        """,
                        (
                            new_rev_id,
                            finding_id,
                            tenant_id,
                            latest["patient_id"],
                            rev_num,
                            latest["claim_type"],
                            json.dumps(latest["claim"], ensure_ascii=True, sort_keys=True),
                            actor_id,
                            "review-correction",
                            json.dumps(latest["scope"], ensure_ascii=True, sort_keys=True),
                            latest["policy_version"],
                            "pending_review",
                            _utc_now(),
                            new_commit,
                            expected_revision_id,
                        ),
                    )
                    for e in latest["edges"]:
                        conn.execute(
                            """
                            INSERT INTO finding_evidence_edges (
                                edge_id, finding_revision_id, tenant_id, evidence_revision_id,
                                relationship, locator_json, verification_fingerprint,
                                citation_valid, citation_validation_json
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
                            """,
                            (
                                str(uuid.uuid4()),
                                new_rev_id,
                                tenant_id,
                                e["evidence_revision_id"],
                                e["relationship"],
                                json.dumps(e["locator"], ensure_ascii=True, sort_keys=True),
                                e["verification_fingerprint"],
                                1,
                                json.dumps(e["citation_validation"], ensure_ascii=True, sort_keys=True),
                            ),
                        )
                    new_revision = {
                        "revision_id": new_rev_id,
                        "revision_number": rev_num,
                        "commit_seq": new_commit,
                    }
                    conn.execute(
                        "UPDATE finding_revisions SET lifecycle_state='superseded' WHERE revision_id=?;",
                        (expected_revision_id,),
                    )
                conn.commit()
                return {
                    "review_id": review_id,
                    "commit_seq": commit_seq,
                    "decision": decision,
                    "new_revision": new_revision,
                }

        return self._store._retry_write(_write)

    def list_reviews(self, *, tenant_id: str, finding_id: str) -> list[dict[str, Any]]:
        rows = self._store.connection.execute(
            """
            SELECT review_id, finding_revision_id, actor_id, decision, reason,
                   evidence_viewed_json, reviewed_at, commit_seq
            FROM clinician_reviews WHERE tenant_id=? AND finding_id=?
            ORDER BY commit_seq ASC;
            """,
            (tenant_id, finding_id),
        ).fetchall()
        return [
            {
                "review_id": str(r["review_id"]),
                "finding_revision_id": str(r["finding_revision_id"]),
                "actor_id": str(r["actor_id"]),
                "decision": str(r["decision"]),
                "reason": r["reason"],
                "evidence_viewed": json.loads(str(r["evidence_viewed_json"])),
                "reviewed_at": str(r["reviewed_at"]),
                "commit_seq": int(r["commit_seq"]),
            }
            for r in rows
        ]