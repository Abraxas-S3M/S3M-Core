"""Referral workflow errors — fail closed on unauthorized or stale handoff state."""


class ReferralError(Exception):
    """Base referral workflow error."""


class ReferralNotFoundError(ReferralError):
    """Unknown referral id."""


class ReferralScopeError(ReferralError):
    """Actor or patient outside authorized fixture scope."""


class ReferralStateError(ReferralError):
    """Action invalid for current referral state."""


class ReferralStaleSummaryError(ReferralError):
    """Underlying evidence changed; clinician review required before delivery."""


class ReferralIdempotencyConflictError(ReferralError):
    """command_key reused with different payload."""


class ReferralConcurrentDecisionError(ReferralError):
    """Simultaneous decisions — revision or terminal state conflict."""