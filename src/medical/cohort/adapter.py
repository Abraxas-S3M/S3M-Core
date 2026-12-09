"""Local Atlas3-aligned adapter — contract metadata only; execution stays on-site."""

from __future__ import annotations

from typing import Any, Dict

from src.medical.cohort.constants import ATLAS3_ADAPTER_ID
from src.medical.cohort.engine import execute_cohort_local, fingerprint_site_run
from src.medical.cohort.models import CohortDefinitionBody, CohortRunResult
from src.medical.integrations.base import IntegrationContract, MedxIntegrationInterface


class Atlas3LocalCohortAdapter(MedxIntegrationInterface):
    """OHDSI Atlas research tier stub: translates approved definitions to local deterministic runs."""

    def contract(self) -> IntegrationContract:
        return IntegrationContract(
            integration_id=ATLAS3_ADAPTER_ID,
            display_name="Atlas3 Local Cohort Adapter",
            category="clinical_research",
            upstream_name="atlas3",
            upstream_commit="394e6821e13d03e20b68f2d9286130ee37ca1f83",
            license_spdx="Apache-2.0",
            status="local_adapter",
            auto_execute=False,
            experimental=True,
        )

    def synthetic_probe(self, *, patient_id: str) -> Dict[str, Any]:
        base = super().synthetic_probe(patient_id=patient_id)
        base.update(
            {
                "adapter": ATLAS3_ADAPTER_ID,
                "mode": "local_cohort_compiler",
                "message": "Cohort execution uses site-local synthetic snapshots; no WebAPI call.",
            }
        )
        return base

    def run_local(
        self,
        *,
        body: CohortDefinitionBody,
        site_id: str,
        data_checkpoint_id: str,
        compatible_data_profile_version: str,
        temporal_cutoff_days: int | None = None,
    ) -> CohortRunResult:
        return execute_cohort_local(
            body=body,
            site_id=site_id,
            data_checkpoint_id=data_checkpoint_id,
            compatible_data_profile_version=compatible_data_profile_version,
            temporal_cutoff_days=temporal_cutoff_days,
        )

    def determinism_fingerprint(self, *, site_id: str, body: CohortDefinitionBody) -> Dict[str, str]:
        return fingerprint_site_run(site_id, body)