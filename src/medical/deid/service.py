"""De-identification orchestration with attestations and platform audit hooks."""

from __future__ import annotations

from typing import Any, Dict, Mapping, Optional

from src.medical.deid.attestation import (
    DeidAttestationStore,
    compute_content_sha256,
    new_attestation_id,
    utc_now_iso,
)
from src.medical.deid.fhir import (
    anonymize_fhir_bundle,
    bundle_sha256,
    fhir_config_sha256,
    fhir_tool_versions,
)
from src.medical.deid.models import DeidAttestation, DeidMethod, ResidualRiskCheck
from src.medical.deid.text import (
    config_sha256,
    deidentify_clinical_text,
    residual_identifier_scan,
    tool_versions,
)
from src.medical.platform_hooks import append_audit


class DeidentificationService:
    def __init__(self, store: Optional[DeidAttestationStore] = None) -> None:
        self._store = store or DeidAttestationStore()

    @property
    def store(self) -> DeidAttestationStore:
        return self._store

    def deidentify_text(
        self,
        *,
        text: str,
        patient_key: str,
        language: str = "en",
        method: DeidMethod = DeidMethod.SAFE_HARBOR,
    ) -> tuple[str, DeidAttestation]:
        input_sha = compute_content_sha256(text)
        result = deidentify_clinical_text(text, patient_key=patient_key, language=language)
        passed, entity_types, scores = residual_identifier_scan(result.text, language=language)
        residual = ResidualRiskCheck(
            passed=passed,
            entity_types=entity_types,
            scores=scores,
            detail="automated_residual_scan",
        )
        if not passed:
            append_audit(
                "deid",
                "residual_risk_failed",
                {"patient_key": patient_key, "entity_types": entity_types},
            )
            raise ValueError("Residual identifier risk check failed")

        output_sha = compute_content_sha256(result.text)
        att = DeidAttestation(
            attestation_id=new_attestation_id(),
            method=method,
            tool_versions=tool_versions(),
            config_sha256=config_sha256(),
            input_sha256=input_sha,
            output_sha256=output_sha,
            residual_risk_checks=residual,
            created_at=utc_now_iso(),
        )
        self._store.append(att)
        append_audit(
            "deid",
            "text_deidentified",
            {
                "attestation_id": att.attestation_id,
                "method": att.method.value,
                "output_sha256": att.output_sha256,
                "date_shift_days": result.date_shift_days,
            },
        )
        return result.text, att

    def deidentify_fhir_bundle(
        self,
        bundle: Mapping[str, Any],
        *,
        method: DeidMethod = DeidMethod.SAFE_HARBOR,
    ) -> tuple[Dict[str, Any], DeidAttestation]:
        input_sha = bundle_sha256(bundle)
        out_bundle = anonymize_fhir_bundle(bundle)
        out_text = str(out_bundle)
        passed, entity_types, scores = residual_identifier_scan(out_text, language="en")
        residual = ResidualRiskCheck(
            passed=passed,
            entity_types=entity_types,
            scores=scores,
            detail="fhir_bundle_residual_scan",
        )
        if not passed:
            append_audit("deid", "fhir_residual_risk_failed", {"entity_types": entity_types})
            raise ValueError("Residual identifier risk check failed on FHIR output")

        output_sha = bundle_sha256(out_bundle)
        att = DeidAttestation(
            attestation_id=new_attestation_id(),
            method=method,
            tool_versions=fhir_tool_versions(),
            config_sha256=fhir_config_sha256(),
            input_sha256=input_sha,
            output_sha256=output_sha,
            residual_risk_checks=residual,
            created_at=utc_now_iso(),
        )
        self._store.append(att)
        append_audit(
            "deid",
            "fhir_deidentified",
            {"attestation_id": att.attestation_id, "output_sha256": output_sha},
        )
        return out_bundle, att
