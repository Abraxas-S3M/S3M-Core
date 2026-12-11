"""Four synthetic MEDX journeys A–D for demo and nightly slow CI (MX-34)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from uuid import uuid4

from src.medical import platform_hooks
from src.medical.e2e.constants import (
    DRAFT_CLINICIAN_REVIEW,
    JOURNEY_A_PATIENT,
    JOURNEY_A_TENANT,
    JOURNEY_A_UNIT,
    JOURNEY_B_PATIENT,
    JOURNEY_B_TENANT,
    JOURNEY_C_PATIENT,
    JOURNEY_C_REPORT_TEXT,
    JOURNEY_D_PATIENT,
)
from src.medical.e2e.treatment_route_scores import assert_r3_statin_ordering, score_treatment_routes
from src.medical.follow_up.clock import FixedClock
from src.medical.follow_up.models import FollowUpResult
from src.medical.follow_up.team_inbox.service import build_follow_up_team_inbox_service
from src.medical.follow_up.workflow_router import FollowUpWorkflowRouter
from src.medical.genomics.constants import DEMO_GENETICS_SOURCE, PATIENT_GENOMICS_PRIMARY
from src.medical.genomics.genetics_view import genetics_queue_summary, genetics_review_panel
from src.medical.genomics.seed import seed_genomics_demo_case
from src.medical.genomics.watch_service import GenomicReinterpretationWatchService
from src.medical.genomics import store as genomics_store
from src.medical.literature.knowledge_port import resolve_knowledge_connector
from src.medical.literature.models import LiteratureQueryRequest, PersonalHealthSignature
from src.medical.literature.service import LiteratureService
from src.medical.military.models import ExposureEvent, MemberReadinessRow
from src.medical.military.service import MilitaryService
from src.medical.military.store import MilitaryStore, get_military_store
from src.medical.model_gateway.followup_runner import FollowUpExtractionGateway
from src.medical.model_gateway.tasks import FollowUpExtractionInput
from src.medical.patient_inputs.models import (
    EntryProvenance,
    ProInstrumentAnswer,
    ProSubmissionRequest,
    ProvenanceSource,
    SupplementScanRequest,
)
from src.medical.patient_inputs.service import PatientInputsService
from src.medical.patient_inputs.store import PatientInputsStore
from src.medical.reminders.models import ReminderKind
from src.medical.reminders.seed import seed_synthetic_reminder_templates
from src.medical.reminders.service import ReminderEngine
from src.medical.reminders.store import ReminderStore
from src.medical.reports.models import PatientStatusGenerateRequest, ReportApprovalRequest
from src.medical.reports.service import ReportsService
from src.medical.reports.store import ReportsStore
from src.medical.rpm.devices import AdapterKind
from src.medical.rpm.service import RpmService
from src.medical.rpm.store import RpmStore, get_rpm_store
from src.medical.telehealth.models import VisitType
from src.medical.telehealth.service import TelehealthService
from src.medical.telehealth.store import TelehealthStore
from src.medical.workflow.capabilities import MedxCapability
from src.medical.workflow.db import get_medx_workflow_connection, migrate_schema, reset_connection_cache
from src.medical.workflow.principal import MedxWorkflowPrincipal
from src.medical.workflow.seed_demo import reset_demo_database


@dataclass
class JourneyStep:
    name: str
    ok: bool
    detail: Dict[str, Any] = field(default_factory=dict)


@dataclass
class JourneyReport:
    journey_id: str
    passed: bool
    steps: List[JourneyStep] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "journey_id": self.journey_id,
            "passed": self.passed,
            "steps": [{"name": s.name, "ok": s.ok, **({"detail": s.detail} if s.detail else {})} for s in self.steps],
        }


def _clinician_principal(*, patient_grants: Optional[List[str]] = None) -> MedxWorkflowPrincipal:
    grants = frozenset(patient_grants or ["*"])
    return MedxWorkflowPrincipal(
        actor_id="e2e-clinician",
        tenant_id=JOURNEY_A_TENANT,
        capabilities=frozenset({MedxCapability.READ, MedxCapability.REVIEW}),
        patient_grants=grants,
        source_grants=frozenset({"*"}),
        auth_source="e2e_synthetic",
    )


def _patient_principal(patient_id: str) -> MedxWorkflowPrincipal:
    return MedxWorkflowPrincipal(
        actor_id="e2e-patient-actor",  # must match consent grantee in tests/demo bootstrap
        tenant_id=JOURNEY_B_TENANT,
        capabilities=frozenset({MedxCapability.PATIENT_RESPOND, MedxCapability.READ}),
        patient_grants=frozenset({patient_id}),
        source_grants=frozenset(),
        auth_source="e2e_synthetic",
    )


def _provenance() -> EntryProvenance:
    now = datetime.now(timezone.utc)
    return EntryProvenance(
        source=ProvenanceSource.PATIENT,
        measured_at=now,
        entered_at=now,
        verified=False,
    )


def run_journey_a_returning_service_member(
    *,
    military_store: Optional[MilitaryStore] = None,
    rpm_store: Optional[RpmStore] = None,
    telehealth_store: Optional[TelehealthStore] = None,
    follow_up_db: str = ":memory:",
) -> JourneyReport:
    """A: PRO + wearable → exposure → overdue imaging → telehealth brief → RPM → readiness."""
    steps: List[JourneyStep] = []
    if military_store is not None:
        get_military_store.cache_clear()
    mil = military_store or get_military_store()
    mil.seed_synthetic_fixtures()
    military = MilitaryService(store=mil)
    clinician = _clinician_principal(patient_grants=["syn-member-*"])

    platform_hooks.grant_consent(
        tenant_id=JOURNEY_A_TENANT,
        subject_id="synthetic",
        category="care_coordination",
        purpose="military_health",
    )
    platform_hooks.grant_consent(
        tenant_id=JOURNEY_A_TENANT,
        subject_id=JOURNEY_A_PATIENT,
        category="patient_reported_outcome",
        purpose="patient_inputs_capture",
    )

    inputs = PatientInputsService(store=PatientInputsStore())
    pro_req = ProSubmissionRequest(
        patient_id=JOURNEY_A_PATIENT,
        instrument_key="phq9",
        answers=[ProInstrumentAnswer(link_id="phq9-q1", value=1)],
        provenance=_provenance(),
    )
    pro_out = inputs.submit_pro(
        principal=_patient_principal(JOURNEY_A_PATIENT),
        patient_id=JOURNEY_A_PATIENT,
        req=pro_req,
    )
    steps.append(JourneyStep("pro_submitted", bool(pro_out.get("entry_id"))))

    if rpm_store is not None:
        get_rpm_store.cache_clear()
    rpm = RpmService(store=rpm_store or get_rpm_store(), wire_follow_up=False)
    device = rpm.register_device(
        patient_id=JOURNEY_A_PATIENT,
        manufacturer="SYN-Wearable",
        model="FieldPatch-v1",
        serial_number=f"SN-{uuid4().hex[:8]}",
    )
    ingest = rpm.ingest_adapter_payload(
        patient_id=JOURNEY_A_PATIENT,
        device_id=str(device["id"]),
        adapter_kind=AdapterKind.HEALTHKIT_EXPORT,
        payload={"samples": [{"type": "healthkit:HKQuantityTypeIdentifierHeartRate", "value": 72}]},
    )
    steps.append(JourneyStep("wearable_ingest", ingest.get("ingested", 0) >= 1))

    military.record_exposure(
        principal=clinician,
        patient_ref=JOURNEY_A_PATIENT,
        event=ExposureEvent(
            event_id=f"e2e-exp-{uuid4().hex[:6]}",
            location="SYN-DEPLOY",
            period_start="2024-01-01",
            period_end="2024-06-30",
            agent_class="combustion_byproduct",
            source="iler_export",
            confidence=0.75,
        ),
    )
    sig = military.exposure_signature(principal=clinician, patient_ref=JOURNEY_A_PATIENT)
    steps.append(
        JourneyStep(
            "exposure_context",
            bool(sig.recommended_protocols),
            {"protocols": [p.protocol_id for p in sig.recommended_protocols]},
        )
    )

    clock = FixedClock(datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc))
    stack = build_follow_up_team_inbox_service(db_path=follow_up_db, clock=clock)
    router = FollowUpWorkflowRouter(stack._follow_up)  # noqa: SLF001
    seeded = router.dispatch(
        {
            "action": "seed_finding",
            "finding_id": "e2e-imaging-ob",
            "patient_id": JOURNEY_A_PATIENT,
            "finding_type": "imaging_follow_up",
            "conclusion": "SYNTHETIC overdue CT surveillance",
            "recommendation": "Schedule contrast CT",
            "owner_id": "care-team-coordinator",
        }
    )
    steps.append(JourneyStep("imaging_obligation", seeded.get("ok") is True))
    inbox = router.query_inbox(
        {"viewer_id": "care-team-coordinator", "role": "clinician", "patient_id": JOURNEY_A_PATIENT}
    )
    steps.append(JourneyStep("imaging_in_inbox", len(inbox.get("items") or []) >= 1))

    th_store = telehealth_store or TelehealthStore(":memory:")
    tele = TelehealthService(store=th_store)
    launch = tele.launch_from_evidence_twin(
        tenant_id=JOURNEY_A_TENANT,
        patient_id=JOURNEY_A_PATIENT,
        clinician_id="e2e-clinician",
        visit_type=VisitType.VIDEO,
        pet_fact_refs=["syn-fact-exposure-protocol", "syn-fact-imaging-due"],
    )
    visit_id = str((launch.get("visit") or {}).get("visit_id") or "")
    tele._previsit.save_questionnaire(visit_id, {"symptoms": "none", "deployment_stress": "low"})  # noqa: SLF001
    visit = tele._store.get_visit(visit_id)  # noqa: SLF001
    brief = tele._previsit.draft_visit_brief(visit)  # noqa: SLF001
    steps.append(
        JourneyStep(
            "telehealth_cited_brief",
            visit_id != "" and bool(brief.citations),
            {"citations": brief.citations, "draft": DRAFT_CLINICIAN_REVIEW in (brief.label or "")},
        )
    )

    panel = rpm.workbench_panel(patient_id=JOURNEY_A_PATIENT)
    enrollments = panel.get("enrollments") or []
    steps.append(
        JourneyStep(
            "rpm_program_touch",
            len(enrollments) >= 1 or bool(panel.get("programs")),
            {"enrollments": len(enrollments)},
        )
    )

    before = military.unit_readiness(principal=clinician, unit_id=JOURNEY_A_UNIT)
    mil.put_member_readiness(
        [
            MemberReadinessRow(
                member_id="e2e-readiness-delta",
                unit_id=JOURNEY_A_UNIT,
                overdue_screenings=2,
                profile_limited=0,
            )
        ]
    )
    after = military.unit_readiness(principal=clinician, unit_id=JOURNEY_A_UNIT)
    steps.append(
        JourneyStep(
            "readiness_aggregate_updated",
            after.headcount > before.headcount and after.k_anonymity_met,
            {"before": before.headcount, "after": after.headcount},
        )
    )

    passed = all(s.ok for s in steps)
    return JourneyReport(journey_id="A_returning_service_member", passed=passed, steps=steps)


def run_journey_b_diabetes_pgx(
    *,
    reports_store: Optional[ReportsStore] = None,
    reminder_store: Optional[ReminderStore] = None,
) -> JourneyReport:
    """B: T2D inputs → interactions + PGx route scores → bilingual report → reminders."""
    steps: List[JourneyStep] = []
    patient = JOURNEY_B_PATIENT
    clinician = _clinician_principal()
    platform_hooks.grant_consent(
        tenant_id=JOURNEY_B_TENANT,
        subject_id=patient,
        category="clinical",
        purpose="care_coordination",
    )
    platform_hooks.grant_consent(
        tenant_id=JOURNEY_B_TENANT,
        subject_id=patient,
        category="reminder_delivery",
        purpose="routine_care_reminders",
    )

    inputs = PatientInputsService(store=PatientInputsStore())
    platform_hooks.grant_consent(
        tenant_id=JOURNEY_B_TENANT,
        subject_id=patient,
        category="patient_reported_outcome",
        purpose="patient_inputs_capture",
    )
    supp = inputs.log_supplement(
        principal=_patient_principal(patient),
        patient_id=patient,
        req=SupplementScanRequest(
            patient_id=patient,
            free_text_botanical="Berberine HCl (synthetic)",
            provenance=_provenance(),
        ),
    )
    steps.append(JourneyStep("supplement_logged", bool(supp.get("entry_id"))))

    phenotypes = {"SLCO1B1": "decreased_function", "CYP2C19": "normal_metabolizer"}
    scores = score_treatment_routes(
        routes=("rosuvastatin", "atorvastatin", "simvastatin"),
        co_medications=["metformin", "berberine"],
        phenotypes=phenotypes,
    )
    r3_ok = assert_r3_statin_ordering(phenotypes)
    steps.append(
        JourneyStep(
            "treatment_route_scores_r3_order",
            r3_ok,
            {"ordered_routes": [s.route_id for s in scores], "top": scores[0].route_id if scores else ""},
        )
    )

    lit = LiteratureService(connector=resolve_knowledge_connector())
    lit_resp = lit.run_query(
        LiteratureQueryRequest(
            phs=PersonalHealthSignature(
                patient_id=patient,
                conditions=["type 2 diabetes mellitus"],
                medications=["metformin"],
                supplements=["berberine"],
                genotype=["SLCO1B1 decreased function"],
            )
        ),
        principal=clinician,
        patient_id=patient,
    )
    steps.append(JourneyStep("literature_evidence", bool(lit_resp.answer_text) and lit_resp.draft_notice))

    reports = ReportsService(store=reports_store or ReportsStore())
    report = reports.generate_patient_status(
        principal=clinician,
        req=PatientStatusGenerateRequest(patient_id=patient, include_narrative_draft=True),
        patient_id=patient,
        new_clinical_finding="SYNTHETIC glycemic variability — clinician review required",
        open_follow_ups=1,
    )
    reports.approve_patient_report(
        principal=clinician,
        report_id=report.report_id,
        req=ReportApprovalRequest(approver_id="e2e-clinician"),
        patient_id=patient,
    )
    released = reports.release_patient_report(report_id=report.report_id)
    en = released.localized["en"]
    ar = released.localized["ar"]
    bilingual = en.fact_keys == ar.fact_keys and "DRAFT" in en.draft_notice
    steps.append(JourneyStep("bilingual_patient_view_after_approval", bilingual))

    rstore = reminder_store or ReminderStore()
    engine = ReminderEngine(store=rstore)
    seed_synthetic_reminder_templates(engine)
    fire_at = (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat()
    rule_id = engine.register_rule_from_schedule(
        patient_id=patient,
        reminder_kind=ReminderKind.MEDICATION.value,
        template_key="medication_dose",
        timezone="UTC",
        rrule=None,
        fire_at=fire_at,
        channels=["in_app"],
        quiet_hours=None,
        language="en",
        linked_resource={},
        critical=False,
        escalation_team_id=None,
        metadata={"journey": "B"},
    )
    created_ids = engine.materialize_instances(rule_id=rule_id, horizon_days=7)
    steps.append(
        JourneyStep(
            "reminders_scheduled",
            bool(rule_id),
            {"rule_id": rule_id, "instances_materialized": len(created_ids)},
        )
    )

    passed = all(s.ok for s in steps)
    return JourneyReport(journey_id="B_t2d_pgx_supplements", passed=passed, steps=steps)


def run_journey_c_lung_nodule(*, follow_up_db: str = ":memory:") -> JourneyReport:
    """C: deterministic report extraction → obligation → escalation → closure audit."""
    steps: List[JourneyStep] = []
    gw = FollowUpExtractionGateway()
    extraction = gw.run_followup_extraction(FollowUpExtractionInput(report_text=JOURNEY_C_REPORT_TEXT))
    out = extraction.output
    steps.append(
        JourneyStep(
            "report_extraction",
            not out.abstain and len(out.findings) >= 1,
            {"producer": out.producer_id},
        )
    )

    clock = FixedClock(datetime(2026, 11, 1, 12, 0, tzinfo=timezone.utc))
    stack = build_follow_up_team_inbox_service(db_path=follow_up_db, clock=clock)
    router = FollowUpWorkflowRouter(stack._follow_up)  # noqa: SLF001
    finding = out.findings[0]
    seeded = router.dispatch(
        {
            "action": "seed_finding",
            "finding_id": f"e2e-nodule-{uuid4().hex[:6]}",
            "patient_id": JOURNEY_C_PATIENT,
            "finding_type": "pulmonary_nodule",
            "conclusion": finding.finding_text,
            "recommendation": finding.recommended_action,
            "owner_id": "care-team-coordinator",
        }
    )
    ob = seeded.get("obligation") or {}
    ob_id = str(ob.get("obligation_id") or "")
    stack.enroll_obligation(obligation_id=ob_id, source_id="synthetic-radiology-pacs")
    steps.append(JourneyStep("obligation_created", seeded.get("ok") is True and ob_id != ""))

    clock.advance_seconds(4 * 24 * 3600)
    esc = stack.process_due_escalations(worker_id="e2e-worker")
    steps.append(JourneyStep("escalation_processed", esc.get("processed", 0) >= 1, esc))

    svc = stack._follow_up  # noqa: SLF001
    result_id = f"res-{uuid4().hex[:8]}"
    svc.register_result(
        FollowUpResult(
            result_id=result_id,
            patient_id=JOURNEY_C_PATIENT,
            finding_id=str(ob.get("finding_id") or "e2e-nodule"),
            result_version=1,
            kind="imaging",
            summary="SYNTHETIC stable nodule on repeat CT",
        )
    )
    svc.record_result_arrival(
        obligation_id=ob_id,
        actor_id="care-team-coordinator",
        result_id=result_id,
        result_version=1,
        expected_revision=1,
        command_key="e2e-arrive",
    )
    svc.record_result_review(
        obligation_id=ob_id,
        actor_id="care-team-coordinator",
        result_id=result_id,
        result_version=1,
        review_id="e2e-review",
        expected_revision=2,
        command_key="e2e-review",
    )
    closed = svc.close_obligation(
        obligation_id=ob_id,
        actor_id="care-team-coordinator",
        result_id=result_id,
        result_version=1,
        review_id="e2e-review",
        expected_revision=3,
        command_key="e2e-close",
    )
    steps.append(
        JourneyStep(
            "closure_audit",
            closed.get("status") == "closed" and closed.get("closure_evidence"),
            {"status": closed.get("status")},
        )
    )
    passed = all(s.ok for s in steps)
    return JourneyReport(journey_id="C_incidental_lung_nodule", passed=passed, steps=steps)


def run_journey_d_oncology_board(*, workflow_db_path: Optional[str] = None) -> JourneyReport:
    """D: somatic/germline rehearsal → evidence + trials stub → board panel → reinterpretation watch."""
    steps: List[JourneyStep] = []
    if workflow_db_path:
        reset_connection_cache()
        reset_demo_database(db_path=workflow_db_path)  # type: ignore[arg-type]
        migrate_schema()
    conn = get_medx_workflow_connection()
    seed_genomics_demo_case(conn)

    principal = MedxWorkflowPrincipal(
        actor_id="e2e-genetics-clinician",
        tenant_id=JOURNEY_A_TENANT,
        capabilities=frozenset({MedxCapability.READ, MedxCapability.REVIEW}),
        patient_grants=frozenset({PATIENT_GENOMICS_PRIMARY, JOURNEY_D_PATIENT}),
        source_grants=frozenset({DEMO_GENETICS_SOURCE}),
        auth_source="e2e_synthetic",
    )
    platform_hooks.grant_consent(
        tenant_id=JOURNEY_A_TENANT,
        subject_id="synthetic",
        category="clinical",
        purpose="genomics_review",
    )

    watch = GenomicReinterpretationWatchService()
    base = watch.ingest_release_fixture("release_v1_baseline.json")
    reclass = watch.ingest_release_fixture("release_v2_pah_reclass.json")
    events = genomics_store.list_reinterpretation_events_for_receipt(conn, reclass["receipt_id"])
    steps.append(
        JourneyStep(
            "variant_evidence_receipt",
            base.get("status") == "ingested" and bool(base.get("receipt_id")),
            {"reinterpretation_events": len(events)},
        )
    )

    queue = genetics_queue_summary(principal=principal)
    panel = genetics_review_panel(principal=principal, patient_id=PATIENT_GENOMICS_PRIMARY)
    lab_rows = panel.get("lab_interpretations") or []
    board_ok = bool(panel.get("synthetic_label")) and len(lab_rows) >= 1
    steps.append(
        JourneyStep(
            "tumor_board_record",
            board_ok,
            {"open_reviews": queue.get("open_genetics_reviews"), "lab_rows": len(lab_rows)},
        )
    )

    connector = resolve_knowledge_connector()
    trials_hits = connector.search_clinical_trials("BRAF synthetic lung oncology")
    steps.append(JourneyStep("trials_lookup_stub", isinstance(trials_hits, list)))

    dup = watch.ingest_release_fixture("release_v2_pah_reclass.json")
    steps.append(
        JourneyStep(
            "reinterpretation_watch_dedup",
            dup.get("status") == "duplicate_receipt",
            {"status": dup.get("status")},
        )
    )

    passed = all(s.ok for s in steps)
    return JourneyReport(journey_id="D_oncology_tumor_board", passed=passed, steps=steps)


def run_all_journeys(**kwargs: Any) -> List[JourneyReport]:
    workflow_db_path = kwargs.pop("workflow_db_path", None)
    return [
        run_journey_a_returning_service_member(**kwargs),
        run_journey_b_diabetes_pgx(),
        run_journey_c_lung_nodule(),
        run_journey_d_oncology_board(workflow_db_path=workflow_db_path),
    ]
