"""Assemble PersonalHealthSignature from Evidence Twin and domain feeds (MX-20)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, List

from src.medical.forecast.baseline import compute_personal_baseline
from src.medical.forecast.fixtures import PATIENT_FORECAST_DEMO, TENANT_FORECAST_DEMO, seed_forecast_demo_patient
from src.medical.genomics import store as genomics_store
from src.medical.genomics.constants import DEMO_GENETICS_SOURCE
from src.medical.military.store import get_military_store
from src.medical.patient_inputs.service import get_patient_inputs_service
from src.medical.pet.service import get_patient_evidence_service
from src.medical.pet.principal import MedxPrincipal
from src.medical.platform_hooks import append_audit, require_consent, t
from src.medical.precision.models import PersonalHealthSignature, SignatureSection, SourceFactRef
from src.medical.precision.ports import med_rec_medication_facts, pgx_profile_facts
from src.medical.rpm.service import get_rpm_service
from src.medical.workflow.db import get_medx_workflow_connection
from src.medical.workflow.principal import MedxWorkflowPrincipal

_SYNTHETIC_VALUES = {
    "care_goal_priority": "symptom_relief_and_function",
    "communication_channel": "portal_message",
    "language": "en",
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _section(key: str, summary: str, facts: List[SourceFactRef], payload: Dict[str, Any]) -> SignatureSection:
    return SignatureSection(section_key=key, summary=summary, source_facts=facts, payload=payload)


def _genomics_section(patient_id: str) -> SignatureSection:
    facts: List[SourceFactRef] = []
    rows: List[Dict[str, Any]] = []
    try:
        genomics_store.ensure_genomics_schema()
        conn = get_medx_workflow_connection()
        for row in conn.execute(
            """
            SELECT lab_finding_id, gene_symbol, variant_key, lab_classification
            FROM medx_genomics_lab_finding WHERE patient_id = ?
            """,
            (patient_id,),
        ):
            rec = dict(row)
            rows.append(rec)
            facts.append(
                SourceFactRef(
                    fact_id=str(rec.get("lab_finding_id") or ""),
                    domain="genomics",
                    resource_type="GermlineFinding",
                    detail=f"{rec.get('gene_symbol')}:{rec.get('variant_key')}",
                )
            )
        if not facts:
            facts.append(
                SourceFactRef(
                    fact_id=f"genomics:none:{patient_id}",
                    domain="genomics",
                    resource_type="GermlineFinding",
                    detail="no germline findings on record",
                )
            )
    except Exception as exc:  # noqa: BLE001 — signature must degrade with explicit facts
        facts.append(
            SourceFactRef(
                fact_id="genomics:read_error",
                domain="genomics",
                resource_type="Error",
                detail=str(exc)[:240],
            )
        )
    summary = f"{len(rows)} germline finding(s) from curated panel"
    return _section("genome", summary, facts, {"findings": rows, "source_id": DEMO_GENETICS_SOURCE})


def _pgx_section(patient_id: str, gaps: List[str]) -> SignatureSection:
    profile, facts, port_gaps = pgx_profile_facts(patient_id)
    gaps.extend(port_gaps)
    summary = "PGx profile integrated when MX-17 is wired"
    return _section("pgx", summary, facts, {"profile": profile})


def _personal_baselines_section(patient_id: str) -> SignatureSection:
    facts: List[SourceFactRef] = []
    payload: Dict[str, Any] = {}
    summary = "Personal baseline unavailable"
    if patient_id == PATIENT_FORECAST_DEMO:
        pet = get_patient_evidence_service()
        principal = MedxPrincipal.demo(tenant_id=TENANT_FORECAST_DEMO, patient_id=patient_id)
        seed = seed_forecast_demo_patient(pet, principal)
        checkpoint = int(seed["checkpoints"][-1])
        baseline = compute_personal_baseline(
            pet._store,
            tenant_id=TENANT_FORECAST_DEMO,
            patient_id=patient_id,
            evidence_checkpoint_commit_seq=checkpoint,
            persist=False,
        )
        payload = baseline
        facts.append(
            SourceFactRef(
                fact_id=str(baseline.get("baseline_id") or f"baseline:{patient_id}"),
                domain="forecast",
                resource_type="PersonalBaseline",
                detail=f"checkpoint_seq={checkpoint}",
            )
        )
        summary = "Forecast personal HbA1c baseline from fenced PET checkpoint"
    else:
        facts.append(
            SourceFactRef(
                fact_id=f"forecast:baseline:none:{patient_id}",
                domain="forecast",
                resource_type="PersonalBaseline",
                detail="no forecast demo seed for patient",
            )
        )
    return _section("personal_baselines", summary, facts, payload)


def _rpm_trends_section(patient_id: str) -> SignatureSection:
    facts: List[SourceFactRef] = []
    panel = get_rpm_service().workbench_panel(patient_id=patient_id)
    programs = panel.get("programs") or []
    for prog in programs:
        key = str(prog.get("program_key") or "rpm")
        facts.append(
            SourceFactRef(
                fact_id=f"rpm:program:{patient_id}:{key}",
                domain="rpm",
                resource_type="RpmProgramTrend",
                detail=str(prog.get("program_display") or key),
            )
        )
    if not facts:
        facts.append(
            SourceFactRef(
                fact_id=f"rpm:none:{patient_id}",
                domain="rpm",
                resource_type="RpmProgramTrend",
                detail="no RPM programs ingested",
            )
        )
    summary = f"{len(programs)} RPM program trend(s)"
    return _section("rpm_trends", summary, facts, {"programs": programs})


def _lifestyle_supplements_section(principal: MedxWorkflowPrincipal, patient_id: str) -> SignatureSection:
    svc = get_patient_inputs_service()
    bundle = svc.clinician_bundle(principal=principal, patient_id=patient_id)
    facts: List[SourceFactRef] = []
    for rec in bundle.patient_reported:
        facts.append(
            SourceFactRef(
                fact_id=rec.entry_id,
                domain="patient_inputs",
                resource_type=rec.input_type,
                detail=f"verified={rec.provenance.verified}",
            )
        )
    med_rows, med_facts, _ = med_rec_medication_facts(patient_id)
    facts.extend(med_facts)
    summary = f"{len(bundle.patient_reported)} patient-reported input(s)"
    return _section(
        "lifestyle_supplements",
        summary,
        facts,
        {"patient_reported": [r.model_dump() for r in bundle.patient_reported], "med_rec_stub": med_rows},
    )


def _exposures_section(patient_id: str) -> SignatureSection:
    store = get_military_store()
    events = store.list_exposures(patient_id)
    facts = [
        SourceFactRef(
            fact_id=str(ev.event_id),
            domain="military",
            resource_type="ExposureEvent",
            detail=str(ev.agent_class),
        )
        for ev in events
    ]
    if not facts:
        facts.append(
            SourceFactRef(
                fact_id=f"military:exposure:none:{patient_id}",
                domain="military",
                resource_type="ExposureEvent",
                detail="no exposure events",
            )
        )
    summary = f"{len(events)} military exposure event(s)"
    return _section(
        "exposures",
        summary,
        facts,
        {"events": [ev.model_dump() for ev in events]},
    )


def _phenotype_history_section(principal: MedxWorkflowPrincipal, patient_id: str) -> SignatureSection:
    svc = get_patient_inputs_service()
    pro_rows = [
        r for r in svc.clinician_bundle(principal=principal, patient_id=patient_id).patient_reported if r.input_type == "pro"
    ]
    facts = [
        SourceFactRef(
            fact_id=r.entry_id,
            domain="patient_inputs",
            resource_type="PatientReportedOutcome",
            detail=str((r.body or {}).get("instrument_key") or "pro"),
        )
        for r in pro_rows
    ]
    if not facts:
        facts.append(
            SourceFactRef(
                fact_id=f"pro:none:{patient_id}",
                domain="patient_inputs",
                resource_type="PatientReportedOutcome",
                detail="no PRO submissions",
            )
        )
    summary = f"{len(pro_rows)} patient-reported outcome instrument(s)"
    return _section("phenotype_history", summary, facts, {"pro_submissions": [r.model_dump() for r in pro_rows]})


def _values_preferences_section(patient_id: str) -> SignatureSection:
    body = dict(_SYNTHETIC_VALUES)
    body["patient_id"] = patient_id
    facts = [
        SourceFactRef(
            fact_id=f"values:synthetic:{patient_id}",
            domain="care_preferences",
            resource_type="SyntheticPreferenceStub",
            detail="synthetic preference fixture until care-plans preference API wires in",
        )
    ]
    return _section("values_preferences", "Synthetic care preference stub", facts, body)


class PersonalHealthSignatureService:
    @require_consent(category="clinical", purpose="care_coordination")
    def build(
        self,
        *,
        principal: MedxWorkflowPrincipal,
        patient_id: str,
    ) -> PersonalHealthSignature:
        if not principal.allows_patient(patient_id) and principal.patient_grants:
            raise PermissionError("patient_grant_required")
        _ = t("precision.signature.banner", locale="en")
        gaps: List[str] = []
        sections = [
            _genomics_section(patient_id),
            _pgx_section(patient_id, gaps),
            _personal_baselines_section(patient_id),
            _rpm_trends_section(patient_id),
            _phenotype_history_section(principal, patient_id),
            _lifestyle_supplements_section(principal, patient_id),
            _exposures_section(patient_id),
            _values_preferences_section(patient_id),
        ]
        sig = PersonalHealthSignature(
            patient_id=patient_id,
            assembled_at=_utc_now(),
            integration_gaps=gaps,
            sections=sections,
        )
        append_audit(
            "precision",
            "personal_health_signature",
            {
                "patient_id": patient_id,
                "sections": len(sections),
                "integration_gaps": gaps,
                "digest": _signature_digest(sig),
            },
        )
        return sig


def _signature_digest(sig: PersonalHealthSignature) -> str:
    payload = sig.model_dump()
    return json.dumps(payload, sort_keys=True, ensure_ascii=True)[:128]


def get_personal_health_signature_service() -> PersonalHealthSignatureService:
    return PersonalHealthSignatureService()
