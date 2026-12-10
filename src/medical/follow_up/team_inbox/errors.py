"""Team inbox errors — fail closed on grant or source validation."""

from __future__ import annotations


class TeamInboxError(Exception):
    pass


class TeamGrantError(TeamInboxError):
    pass


class UnauthorizedUrgencySourceError(TeamInboxError):
    pass


class ReferralError(TeamInboxError):
    pass