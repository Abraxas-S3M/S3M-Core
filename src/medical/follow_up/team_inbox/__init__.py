"""Department-scoped follow-up team inbox — coverage, referrals, and durable escalation."""

from src.medical.follow_up.team_inbox.service import (
    FollowUpTeamInboxService,
    build_follow_up_team_inbox_service,
    get_follow_up_team_inbox_service,
)

__all__ = [
    "FollowUpTeamInboxService",
    "build_follow_up_team_inbox_service",
    "get_follow_up_team_inbox_service",
]