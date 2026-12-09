"""Clinician follow-up inbox and durable obligations (synthetic MEDX demo)."""

from src.medical.follow_up.service import FollowUpInboxService, get_follow_up_inbox_service
from src.medical.follow_up.workflow_router import FollowUpWorkflowRouter

__all__ = [
    "FollowUpInboxService",
    "FollowUpWorkflowRouter",
    "get_follow_up_inbox_service",
]