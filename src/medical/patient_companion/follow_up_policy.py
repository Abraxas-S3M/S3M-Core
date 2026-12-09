"""Versioned patient companion fixture policy."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List

import yaml

from src.medical.patient_companion.follow_up_domain_models import PermittedResponseType, SharingScope


@dataclass(frozen=True)
class PatientCompanionPolicy:
    policy_id: str
    policy_version: int
    device_diary_requires_consent: bool
    allow_late_submission: bool
    allow_correction_after_review: bool
    map_result_kind: str
    consent_scope_purpose: Dict[str, str]

    @classmethod
    def load(cls, path: Path | None = None) -> "PatientCompanionPolicy":
        cfg_path = path or Path(__file__).resolve().parents[3] / "configs/medical/patient_companion_policy_v1.yaml"
        raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
        response = raw.get("response") or {}
        scopes_raw = response.get("consent_scopes") or {}
        scopes = {str(k): str(v) for k, v in scopes_raw.items()}
        return cls(
            policy_id=str(raw.get("policy_id") or "medx.patient_companion.synthetic"),
            policy_version=int(raw.get("policy_version") or 1),
            device_diary_requires_consent=bool(response.get("device_diary_requires_consent", True)),
            allow_late_submission=bool(response.get("allow_late_submission", False)),
            allow_correction_after_review=bool(response.get("allow_correction_after_review", True)),
            map_result_kind=str(response.get("map_result_kind") or "patient_report"),
            consent_scope_purpose=scopes,
        )

    def purpose_for_scope(self, scope: SharingScope) -> str:
        return self.consent_scope_purpose.get(scope.value, f"Synthetic {scope.value} sharing")

    def default_permitted_types(self) -> List[PermittedResponseType]:
        return [PermittedResponseType.TEXT, PermittedResponseType.SYMPTOM_SCALE]