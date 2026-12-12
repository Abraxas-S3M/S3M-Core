"""Personalized diagnostic profile — R4 numerics + optional MedGemma narrative draft."""

from __future__ import annotations

import hashlib
import json
from typing import List, Mapping, Optional, Sequence
from uuid import uuid4

from src.medical.flags import medx_inference_enabled
from src.medical.platform_hooks import append_audit, require_consent, t
from src.medical.precision.diagnostic_confidence import differential, next_best_test
from src.medical.precision.dx_lr_loader import (
    LrTableError,
    load_lr_table,
    table_available_tests,
    table_other_mass,
    table_to_candidates,
)
from src.medical.regulatory.basis import basis_for_differential
from src.medical.precision.models import (
    DECISION_SUPPORT_LABEL,
    DifferentialDxRow,
    FindingProvenance,
    NextBestTestRow,
    NumericDifferentialSnapshot,
    PersonalizedDiagnosticProfile,
    SourceFactRef,
)
from src.medical.workflow.principal import MedxWorkflowPrincipal


def _numeric_digest(payload: Mapping[str, object]) -> str:
    blob = json.dumps(payload, sort_keys=True, ensure_ascii=True)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _serialize_numeric(
    *,
    table_id: str,
    table_version: str,
    other_mass: float,
    conditional_independence: bool,
    dx_rows: List[DifferentialDxRow],
    nbt_rows: List[NextBestTestRow],
    missing: List[str],
) -> NumericDifferentialSnapshot:
    body = {
        "table_id": table_id,
        "table_version": table_version,
        "other_mass": other_mass,
        "conditional_independence_assumption": conditional_independence,
        "differential": [r.model_dump() for r in dx_rows],
        "next_best_tests": [r.model_dump() for r in nbt_rows],
        "missing_findings": missing,
    }
    return NumericDifferentialSnapshot(
        table_id=table_id,
        table_version=table_version,
        other_mass=other_mass,
        conditional_independence_assumption=conditional_independence,
        differential=dx_rows,
        next_best_tests=nbt_rows,
        missing_findings=missing,
        digest=_numeric_digest(body),
    )


def _missing_findings(findings: Mapping[str, Optional[bool]], tests: List[str]) -> List[str]:
    return sorted({t for t in tests if findings.get(t) is None})


def _build_finding_provenance(
    findings: Mapping[str, Optional[bool]],
    explicit: Mapping[str, List[SourceFactRef]],
) -> List[FindingProvenance]:
    out: List[FindingProvenance] = []
    keys = sorted(set(findings.keys()) | set(explicit.keys()))
    for key in keys:
        refs = list(explicit.get(key) or [])
        if not refs:
            refs = [
                SourceFactRef(
                    fact_id=f"finding:unattributed:{key}",
                    domain="precision",
                    resource_type="FindingAssertion",
                    detail="client did not supply source_facts; clinician must verify",
                )
            ]
        out.append(FindingProvenance(finding_id=key, present=findings.get(key), source_facts=refs))
    return out


def _deterministic_narrative(numeric: NumericDifferentialSnapshot) -> str:
    lines = [
        "DRAFT — clinician review required",
        DECISION_SUPPORT_LABEL,
        "Conditional independence assumed across findings (see numeric.conditional_independence_assumption).",
        "Ranked differential:",
    ]
    for row in numeric.differential:
        pct = round(row.probability * 100.0, 2)
        lines.append(f"  - {row.dx_id}: {pct}%")
    if numeric.next_best_tests:
        top = numeric.next_best_tests[0]
        lines.append(
            f"Next best test (expected information gain {top.expected_information_gain_bits} bits): {top.test_id}"
        )
    if numeric.missing_findings:
        lines.append(f"Missing information: {', '.join(numeric.missing_findings)}")
    return "\n".join(lines)


def _gateway_narrative(
    *,
    tenant_id: str,
    patient_id: str,
    numeric: NumericDifferentialSnapshot,
) -> Optional[str]:
    try:
        from src.medical.model_gateway.gateway import get_medx_model_gateway
        from src.medical.model_gateway.models import DataClassification, GatewayMessage, GatewayRequest
    except ImportError:
        return None

    gw = get_medx_model_gateway()
    numeric_json = json.dumps(numeric.model_dump(), sort_keys=True)
    req = GatewayRequest(
        request_id=str(uuid4()),
        tenant_id=tenant_id or "synthetic-tenant-a",
        task_id="precision_differential_narrative",
        purpose="clinician_decision_support_narrative",
        data_classification=DataClassification.SYNTHETIC,
        messages=[
            GatewayMessage(
                role="system",
                content=(
                    "Write a brief clinician-facing narrative explaining the attached numeric differential. "
                    "Do not change probabilities or test rankings. Label decision support, not diagnosis."
                ),
            ),
            GatewayMessage(
                role="user",
                content=f"patient_id={patient_id}\nnumeric_snapshot={numeric_json}",
            ),
        ],
        max_output_tokens=768,
        evidence_refs=[numeric.digest],
    )
    resp = gw.invoke(req)
    if resp.status != "ok" or not resp.text:
        return None
    return resp.text.strip()


class PersonalizedDiagnosticService:
    @require_consent(category="clinical", purpose="care_coordination")
    def build_profile(
        self,
        *,
        principal: MedxWorkflowPrincipal,
        patient_id: str,
        table_id: str,
        findings: Mapping[str, Optional[bool]],
        finding_provenance: Mapping[str, List[SourceFactRef]],
        request_narrative: bool = False,
        patient_hpo_ids: Optional[Sequence[str]] = None,
        symptom_texts: Optional[Sequence[str]] = None,
        include_rare_disease_candidates: bool = False,
    ) -> PersonalizedDiagnosticProfile:
        if not principal.allows_patient(patient_id) and principal.patient_grants:
            raise PermissionError("patient_grant_required")
        _ = t("precision.differential.banner", locale="en")
        try:
            table = load_lr_table(table_id)
        except LrTableError as exc:
            raise ValueError(str(exc)) from exc

        candidates = table_to_candidates(table)
        rare_rows = []
        rare_sources: dict[str, str] = {}
        if include_rare_disease_candidates and (patient_hpo_ids or symptom_texts):
            from src.medical.disease_knowledge.hpo_mapping import map_findings_to_hpo
            from src.medical.disease_knowledge.rare_candidates import (
                append_r4_candidates,
                rare_disease_considerations,
            )
            from src.medical.disease_knowledge.service import get_disease_knowledge_service

            dk_svc = get_disease_knowledge_service()
            store = dk_svc._ensure_store()
            hpo_ids = map_findings_to_hpo(
                explicit_hpo_ids=list(patient_hpo_ids or []),
                symptom_texts=list(symptom_texts or []),
                store=store,
            )
            rare_rows = rare_disease_considerations(store, hpo_ids)
            candidates = append_r4_candidates(candidates, rare_rows)
            for row in rare_rows:
                rare_sources[f"rare:{row.disease_id}"] = row.source

        other_mass = table_other_mass(table)
        tests = table_available_tests(table)
        if not tests:
            tests = sorted({k for c in candidates for k in c.lr.keys()})

        dx_results = differential(candidates, findings, other_mass=other_mass)
        dx_rows = [
            DifferentialDxRow(
                dx_id=r.dx_id,
                probability=r.probability,
                contributions=list(r.contributions),
                source=rare_sources.get(r.dx_id),
            )
            for r in dx_results
        ]
        nbt = next_best_test(candidates, findings, tests)
        nbt_rows = [NextBestTestRow(test_id=t, expected_information_gain_bits=g) for t, g in nbt]
        missing = _missing_findings(findings, tests)

        numeric = _serialize_numeric(
            table_id=table_id,
            table_version=str(table.get("version") or ""),
            other_mass=other_mass,
            conditional_independence=bool(table.get("conditional_independence_assumption", True)),
            dx_rows=dx_rows,
            nbt_rows=nbt_rows,
            missing=missing,
        )

        prov = _build_finding_provenance(findings, finding_provenance)
        narrative: Optional[str] = None
        inference_used = False
        if request_narrative:
            if medx_inference_enabled():
                narrative = _gateway_narrative(
                    tenant_id=principal.tenant_id or "synthetic-tenant-a",
                    patient_id=patient_id,
                    numeric=numeric,
                )
                inference_used = narrative is not None
            if narrative is None:
                narrative = _deterministic_narrative(numeric)

        profile = PersonalizedDiagnosticProfile(
            patient_id=patient_id,
            numeric=numeric,
            finding_provenance=prov,
            narrative_draft=narrative,
            inference_used=inference_used,
            rare_disease_considerations=rare_rows,
            basis=basis_for_differential(
                table_id=table_id,
                table_version=numeric.table_version,
                digest=numeric.digest,
            ),
        )
        append_audit(
            "precision",
            "personalized_diagnostic_profile",
            {
                "patient_id": patient_id,
                "table_id": table_id,
                "numeric_digest": numeric.digest,
                "inference_used": inference_used,
            },
        )
        return profile


def get_personalized_diagnostic_service() -> PersonalizedDiagnosticService:
    return PersonalizedDiagnosticService()
