"""Seed synthetic research workspace grants, cohorts, and federated aggregates."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from src.medical.research.authz import ResearchPurposeGrant
from src.medical.research.cohort import build_demo_cohort_approval
from src.medical.research.constants import DEFAULT_RESEARCH_POLICY, DEMO_TENANT_ID
from src.medical.research.federated import demo_aggregate_catalog
from src.medical.research.models import StudyPurpose
from src.medical.research.repository import ResearchRepository


def seed_research_demo(repo: ResearchRepository, *, tenant_id: str = DEMO_TENANT_ID) -> dict:
    cohort = build_demo_cohort_approval(tenant_id=tenant_id)
    repo.upsert_cohort(cohort)
    for cell in demo_aggregate_catalog(tenant_id=tenant_id):
        repo.upsert_aggregate(cell)

    future = (datetime.now(timezone.utc) + timedelta(days=90)).isoformat()
    expired = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()

    grants = [
        ResearchPurposeGrant(
            approval_id="approval-completeness-active",
            tenant_id=tenant_id,
            study_purpose=StudyPurpose.COHORT_COMPLETENESS,
            cohort_approval_id=cohort.cohort_approval_id,
            approved_cohort_version=cohort.version,
            policy_version=DEFAULT_RESEARCH_POLICY,
            expires_at=future,
            approved_by="irb-demo",
        ),
        ResearchPurposeGrant(
            approval_id="approval-forecast-active",
            tenant_id=tenant_id,
            study_purpose=StudyPurpose.FORECAST_PERFORMANCE,
            cohort_approval_id=cohort.cohort_approval_id,
            approved_cohort_version=cohort.version,
            policy_version=DEFAULT_RESEARCH_POLICY,
            expires_at=future,
            approved_by="irb-demo",
        ),
        ResearchPurposeGrant(
            approval_id="approval-expired-demo",
            tenant_id=tenant_id,
            study_purpose=StudyPurpose.COHORT_COMPLETENESS,
            cohort_approval_id=cohort.cohort_approval_id,
            approved_cohort_version=cohort.version,
            policy_version=DEFAULT_RESEARCH_POLICY,
            expires_at=expired,
            approved_by="irb-demo",
        ),
        ResearchPurposeGrant(
            approval_id="approval-forecast-restricted-policy",
            tenant_id=tenant_id,
            study_purpose=StudyPurpose.FORECAST_PERFORMANCE,
            cohort_approval_id=cohort.cohort_approval_id,
            approved_cohort_version=cohort.version,
            policy_version="medx.research_policy.v1.no_calibration",
            expires_at=future,
            approved_by="irb-demo",
        ),
        ResearchPurposeGrant(
            approval_id="approval-export-restricted",
            tenant_id=tenant_id,
            study_purpose=StudyPurpose.FORECAST_PERFORMANCE,
            cohort_approval_id=cohort.cohort_approval_id,
            approved_cohort_version=cohort.version,
            policy_version=DEFAULT_RESEARCH_POLICY,
            expires_at=future,
            approved_by="irb-demo",
            export_allowed=False,
        ),
    ]
    for grant in grants:
        repo.upsert_grant(grant)

    return {
        "tenant_id": tenant_id,
        "cohort_approval_id": cohort.cohort_approval_id,
        "cohort_version": cohort.version,
        "aggregate_id": "agg-synth-forecast-demo",
        "active_approvals": {
            StudyPurpose.COHORT_COMPLETENESS.value: "approval-completeness-active",
            StudyPurpose.FORECAST_PERFORMANCE.value: "approval-forecast-active",
        },
    }