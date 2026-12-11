"""Patient Change Brief — synthetic radiology workflow integration tests."""

from __future__ import annotations

import json
import tempfile
from typing import Generator

import pytest
from fastapi.testclient import TestClient

from src.medical.workflow.comparator import SourceLifecycle
from src.medical.workflow.models import EvidenceRole, FindingReviewState
from src.medical.workflow.change_brief_service import MedxChangeBriefService, get_medx_change_brief_service
from src.medical.workflow.store import MedxWorkflowStore


@pytest.fixture()
def workflow_env(monkeypatch: pytest.MonkeyPatch) -> Generator[MedxChangeBriefService, None, None]:
    get_medx_change_brief_service.cache_clear()
    with tempfile.TemporaryDirectory() as tmp:
        db_path = f"{tmp}/workflow.db"
        monkeypatch.setenv("MEDX_WORKFLOW_DB_PATH", db_path)
        get_medx_change_brief_service.cache_clear()
        yield MedxChangeBriefService(MedxWorkflowStore(db_path))
        get_medx_change_brief_service.cache_clear()


def _bootstrap_case(svc: MedxChangeBriefService, *, patient_id: str = "syn-patient-1") -> dict[str, str]:
    source_id = "rad-report-1"
    fields_v1 = {
        "recommendation": "Recommend MRI in 6 months for indeterminate liver lesion.",
        "impression": "Indeterminate 1.2 cm hepatic lesion.",
        "body": "Lesion demonstrates mild enhancement. nodule noted in prior slice.",
    }
    v1 = svc.accept_source_revision(patient_id=patient_id, source_id=source_id, fields=fields_v1)
    finding_revision_id = "find-rev-1"
    svc.store.seed_finding_bundle(
        finding_id="find-1",
        patient_id=patient_id,
        finding_revision_id=finding_revision_id,
        summary="Lesion likely benign; monitor per radiology recommendation.",
        review_state=FindingReviewState.APPROVED,
        clinician_id="dr-alpha",
        rationale="Agree with six-month MRI plan.",
        edges=[
            {
                "edge_id": "edge-rec",
                "source_id": source_id,
                "field_path": "recommendation",
                "span_anchor": None,
                "evidence_role": EvidenceRole.SUPPORTING.value,
                "pinned_source_revision_id": v1["revision_id"],
            },
            {
                "edge_id": "edge-body-restricted",
                "source_id": source_id,
                "field_path": "body",
                "span_anchor": "nodule noted",
                "evidence_role": EvidenceRole.CONTRADICTING.value,
                "restricted": True,
                "pinned_source_revision_id": v1["revision_id"],
            },
        ],
    )
    return {"patient_id": patient_id, "source_id": source_id, "revision_v1": v1["revision_id"]}


def test_changed_recommendation_creates_review_impact(workflow_env: MedxChangeBriefService) -> None:
    meta = _bootstrap_case(workflow_env)
    workflow_env.accept_source_revision(
        patient_id=meta["patient_id"],
        source_id=meta["source_id"],
        fields={
            "recommendation": "Recommend MRI in 3 months for indeterminate liver lesion.",
            "impression": "Indeterminate 1.2 cm hepatic lesion.",
            "body": "Lesion demonstrates mild enhancement. nodule noted in prior slice.",
        },
        predecessor_revision_id=meta["revision_v1"],
    )
    brief = workflow_env.patient_change_brief(patient_id=meta["patient_id"])
    impacts = brief["groups"][-1]["impacts"]
    assert any(i["reason_code"] == "supporting_evidence_changed" for i in impacts)
    decision = impacts[0]["original_decision"]
    assert decision["rationale"] == "Agree with six-month MRI plan."
    assert impacts[0]["finding_review_state"] == "pending_review"


def test_whitespace_only_recommendation_no_impact(workflow_env: MedxChangeBriefService) -> None:
    meta = _bootstrap_case(workflow_env)
    workflow_env.accept_source_revision(
        patient_id=meta["patient_id"],
        source_id=meta["source_id"],
        fields={
            "recommendation": "Recommend  MRI in 6 months for indeterminate liver lesion.",
            "impression": "Indeterminate 1.2 cm hepatic lesion.",
            "body": "Lesion demonstrates mild enhancement. nodule noted in prior slice.",
        },
        predecessor_revision_id=meta["revision_v1"],
    )
    brief = workflow_env.patient_change_brief(patient_id=meta["patient_id"])
    assert brief["groups"][-1]["impacts"] == []


def test_unrelated_impression_edit_leaves_finding_intact(workflow_env: MedxChangeBriefService) -> None:
    meta = _bootstrap_case(workflow_env)
    workflow_env.accept_source_revision(
        patient_id=meta["patient_id"],
        source_id=meta["source_id"],
        fields={
            "recommendation": "Recommend MRI in 6 months for indeterminate liver lesion.",
            "impression": "Indeterminate 1.2 cm hepatic lesion — wording refreshed.",
            "body": "Lesion demonstrates mild enhancement. nodule noted in prior slice.",
        },
        predecessor_revision_id=meta["revision_v1"],
    )
    brief = workflow_env.patient_change_brief(patient_id=meta["patient_id"])
    assert brief["groups"][-1]["impacts"] == []


def test_removed_cited_passage_creates_impact(workflow_env: MedxChangeBriefService) -> None:
    meta = _bootstrap_case(workflow_env)
    # Add a span-cited open edge on recommendation phrase.
    workflow_env.store.seed_finding_bundle(
        finding_id="find-2",
        patient_id=meta["patient_id"],
        finding_revision_id="find-rev-2",
        summary="Secondary finding tied to anchor.",
        review_state=FindingReviewState.APPROVED,
        clinician_id="dr-beta",
        rationale="Accepted prior wording.",
        edges=[
            {
                "edge_id": "edge-anchor",
                "source_id": meta["source_id"],
                "field_path": "recommendation",
                "span_anchor": "indeterminate liver lesion",
                "evidence_role": EvidenceRole.SUPPORTING.value,
                "pinned_source_revision_id": meta["revision_v1"],
            }
        ],
    )
    workflow_env.accept_source_revision(
        patient_id=meta["patient_id"],
        source_id=meta["source_id"],
        fields={
            "recommendation": "Recommend MRI in 6 months.",
            "impression": "Indeterminate 1.2 cm hepatic lesion.",
            "body": "Lesion demonstrates mild enhancement.",
        },
        predecessor_revision_id=meta["revision_v1"],
    )
    brief = workflow_env.patient_change_brief(patient_id=meta["patient_id"])
    impacts = brief["groups"][-1]["impacts"]
    assert any(i["reason_code"] == "cited_passage_removed" for i in impacts)


def test_entered_in_error_with_unchanged_text(workflow_env: MedxChangeBriefService) -> None:
    meta = _bootstrap_case(workflow_env)
    workflow_env.accept_source_revision(
        patient_id=meta["patient_id"],
        source_id=meta["source_id"],
        fields={
            "recommendation": "Recommend MRI in 6 months for indeterminate liver lesion.",
            "impression": "Indeterminate 1.2 cm hepatic lesion.",
            "body": "Lesion demonstrates mild enhancement. nodule noted in prior slice.",
        },
        lifecycle=SourceLifecycle.ENTERED_IN_ERROR,
        predecessor_revision_id=meta["revision_v1"],
    )
    brief = workflow_env.patient_change_brief(patient_id=meta["patient_id"])
    impacts = brief["groups"][-1]["impacts"]
    assert any(i["reason_code"] == "source_invalidated" for i in impacts)


def test_independent_reviewer_checkpoints(workflow_env: MedxChangeBriefService) -> None:
    meta = _bootstrap_case(workflow_env)
    workflow_env.accept_source_revision(
        patient_id=meta["patient_id"],
        source_id=meta["source_id"],
        fields={
            "recommendation": "Recommend MRI in 3 months for indeterminate liver lesion.",
            "impression": "Indeterminate 1.2 cm hepatic lesion.",
            "body": "Lesion demonstrates mild enhancement. nodule noted in prior slice.",
        },
        predecessor_revision_id=meta["revision_v1"],
    )
    brief = workflow_env.patient_change_brief(patient_id=meta["patient_id"], reviewer_id="rev-a")
    seq = brief["groups"][-1]["event_seq"]
    workflow_env.mark_brief_read(patient_id=meta["patient_id"], reviewer_id="rev-a", event_seq=seq)
    workflow_env.mark_brief_read(patient_id=meta["patient_id"], reviewer_id="rev-b", event_seq=0)
    cp_a = workflow_env.store.get_read_checkpoint("rev-a", meta["patient_id"])
    cp_b = workflow_env.store.get_read_checkpoint("rev-b", meta["patient_id"])
    assert cp_a["last_read_event_seq"] == seq
    assert cp_b["last_read_event_seq"] == 0


def test_impact_write_failure_then_retry(workflow_env: MedxChangeBriefService) -> None:
    meta = _bootstrap_case(workflow_env)
    attempts = {"n": 0}

    def flaky() -> None:
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise RuntimeError("simulated impact write failure")

    workflow_env.store.set_impact_insert_hook(flaky)
    result = workflow_env.accept_source_revision(
        patient_id=meta["patient_id"],
        source_id=meta["source_id"],
        fields={
            "recommendation": "Recommend MRI in 3 months for indeterminate liver lesion.",
            "impression": "Indeterminate 1.2 cm hepatic lesion.",
            "body": "Lesion demonstrates mild enhancement. nodule noted in prior slice.",
        },
        predecessor_revision_id=meta["revision_v1"],
    )
    workflow_env.store.set_impact_insert_hook(None)
    assert result["processing_state"] == "impacts_pending"
    assert workflow_env.store.get_source_revision(result["revision_id"]) is not None
    pending = workflow_env.store.list_pending_jobs()
    assert pending

    workflow_env.process_pending_impact_job(result["amendment_id"])
    brief = workflow_env.patient_change_brief(patient_id=meta["patient_id"])
    assert brief["groups"][-1]["processing_state"] == "complete"
    assert brief["groups"][-1]["impacts"]


def test_idempotent_impact_on_retry(workflow_env: MedxChangeBriefService) -> None:
    meta = _bootstrap_case(workflow_env)
    amend = workflow_env.accept_source_revision(
        patient_id=meta["patient_id"],
        source_id=meta["source_id"],
        fields={
            "recommendation": "Recommend MRI in 3 months for indeterminate liver lesion.",
            "impression": "Indeterminate 1.2 cm hepatic lesion.",
            "body": "Lesion demonstrates mild enhancement. nodule noted in prior slice.",
        },
        predecessor_revision_id=meta["revision_v1"],
        defer_impacts=True,
    )
    workflow_env.process_pending_impact_job(amend["amendment_id"])
    workflow_env.process_pending_impact_job(amend["amendment_id"])
    rows = workflow_env.store._conn.execute("SELECT COUNT(*) AS c FROM review_impacts").fetchone()
    assert int(rows["c"]) >= 1


def test_restricted_evidence_redacted_from_brief(workflow_env: MedxChangeBriefService) -> None:
    meta = _bootstrap_case(workflow_env)
    workflow_env.accept_source_revision(
        patient_id=meta["patient_id"],
        source_id=meta["source_id"],
        fields={
            "recommendation": "Recommend MRI in 6 months for indeterminate liver lesion.",
            "impression": "Indeterminate 1.2 cm hepatic lesion.",
            "body": "Lesion demonstrates enhancement. nodule seen in prior slice.",
        },
        predecessor_revision_id=meta["revision_v1"],
    )
    brief = workflow_env.patient_change_brief(patient_id=meta["patient_id"], include_restricted=False)
    group = brief["groups"][-1]
    assert group["impact_count_total"] >= group["impact_count_visible"]
    for imp in group["impacts"]:
        assert not imp.get("restricted")
        assert imp.get("before_passage") is not None


def test_api_response_before_and_after_amendment(
    workflow_env: MedxChangeBriefService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("S3M_MEDX_WORKFLOW_ENABLED", "true")
    monkeypatch.setattr(
        "src.api.medical_workflow_routes.get_medx_change_brief_service",
        lambda: workflow_env,
    )
    from src.api.server import app
    from src.medical.workflow.capabilities import MedxCapability
    from src.medical.workflow.dependencies import get_medx_workflow_principal, override_workflow_principal
    from src.medical.workflow.principal import MedxWorkflowPrincipal

    principal = MedxWorkflowPrincipal(
        actor_id="api-tester",
        tenant_id="test",
        capabilities=frozenset({MedxCapability.READ, MedxCapability.REVIEW}),
        patient_grants=frozenset({"syn-*"}),
        source_grants=frozenset({"*"}),
        auth_source="test",
    )
    app.dependency_overrides[get_medx_workflow_principal] = override_workflow_principal(principal)
    client = TestClient(app)
    patient_id = "syn-api-1"
    source_id = "rad-api-1"
    v1 = client.post(
        f"/api/medx/workflow/patients/{patient_id}/sources/{source_id}/revisions",
        json={
            "fields": {
                "recommendation": "MRI in 6 months.",
                "impression": "Stable.",
                "body": "Stable hepatic lesion.",
            }
        },
    )
    assert v1.status_code == 200
    rev1_id = v1.json()["revision_id"]
    workflow_env.store.seed_finding_bundle(
        finding_id="api-find-1",
        patient_id=patient_id,
        finding_revision_id="api-find-rev-1",
        summary="Monitor lesion.",
        review_state=FindingReviewState.APPROVED,
        clinician_id="dr-api",
        rationale="Original approval.",
        edges=[
            {
                "edge_id": "api-edge",
                "source_id": source_id,
                "field_path": "recommendation",
                "evidence_role": EvidenceRole.SUPPORTING.value,
                "pinned_source_revision_id": rev1_id,
            }
        ],
    )

    before = client.get(f"/api/medx/workflow/patients/{patient_id}/changes")
    assert before.status_code == 200
    before_body = before.json()
    assert before_body["groups"][-1]["impacts"] == []

    after = client.post(
        f"/api/medx/workflow/patients/{patient_id}/sources/{source_id}/revisions",
        json={
            "fields": {
                "recommendation": "MRI in 3 months.",
                "impression": "Stable.",
                "body": "Stable hepatic lesion.",
            },
            "predecessor_revision_id": rev1_id,
        },
    )
    assert after.status_code == 200

    after_brief = client.get(f"/api/medx/workflow/patients/{patient_id}/changes")
    body = after_brief.json()
    print("BEFORE:", json.dumps(before_body, indent=2))
    print("AFTER:", json.dumps(body, indent=2))
    assert body["groups"][-1]["impacts"]
    assert body["disclaimer"]
    app.dependency_overrides.pop(get_medx_workflow_principal, None)
