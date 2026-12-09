"""Versioned cohort approvals — synthetic eligibility criteria for aggregate studies."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any, Dict, List


@dataclass(frozen=True)
class CohortApprovalRecord:
    cohort_approval_id: str
    version: str
    tenant_id: str
    label: str
    criteria: Dict[str, Any]
    digest: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "cohort_approval_id": self.cohort_approval_id,
            "version": self.version,
            "tenant_id": self.tenant_id,
            "label": self.label,
            "criteria": self.criteria,
            "digest": self.digest,
            "synthetic_only": True,
        }


def cohort_digest(criteria: Dict[str, Any]) -> str:
    payload = json.dumps(criteria, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def build_demo_cohort_approval(*, tenant_id: str) -> CohortApprovalRecord:
    criteria = {
        "synthetic_label": "MEDX_DEMO_COHORT_V2",
        "min_sites": 2,
        "required_metrics": ["forecast_eligible", "outcome_observed", "hba1c_window_days"],
        "horizon_days": 90,
    }
    return CohortApprovalRecord(
        cohort_approval_id="cohort-approval-synth-demo",
        version="2.0.0",
        tenant_id=tenant_id,
        label="Synthetic multi-site forecast cohort (demo)",
        criteria=criteria,
        digest=cohort_digest(criteria),
    )


def cohort_version_lineage() -> List[str]:
    return ["1.0.0", "2.0.0"]