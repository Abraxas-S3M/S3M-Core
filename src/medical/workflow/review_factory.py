"""Factories for clinician specialist review services."""

from __future__ import annotations

from functools import lru_cache
import os

from src.medical.workflow.change_brief_service import MedxChangeBriefService, get_medx_change_brief_service
from src.medical.workflow.demo_change_brief_bridge import get_demo_change_brief_service
from src.medical.workflow.specialist_review_service import MedxSpecialistReviewService
from src.medical.workflow.store import MedxWorkflowStore


@lru_cache(maxsize=1)
def get_demo_specialist_review_service() -> MedxSpecialistReviewService:
    change_brief = get_demo_change_brief_service()
    return MedxSpecialistReviewService(change_brief.store, change_brief)


def reset_review_service_caches() -> None:
    get_demo_specialist_review_service.cache_clear()
    get_workflow_specialist_review_service.cache_clear()


@lru_cache(maxsize=1)
def get_workflow_specialist_review_service() -> MedxSpecialistReviewService:
    if (os.environ.get("S3M_MEDX_DEMO_DB") or "").strip():
        return get_demo_specialist_review_service()
    change_brief = get_medx_change_brief_service()
    return MedxSpecialistReviewService(change_brief.store, change_brief)