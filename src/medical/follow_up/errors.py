"""Follow-up workflow errors — fail closed on ambiguous or unauthorized actions."""


class FollowUpError(Exception):
    """Base error for clinician obligation workflow."""


class StaleRevisionError(FollowUpError):
    """Optimistic concurrency — expected_revision did not match."""


class UnauthorizedRecipientError(FollowUpError):
    """Transfer accept attempted by non-proposed owner."""


class ClosureEvidenceError(FollowUpError):
    """Closure blocked — missing or wrong-patient result/review."""


class IdempotencyConflictError(FollowUpError):
    """Same command_key reused with a different payload."""


class InvalidActionError(FollowUpError):
    """Action not valid for current obligation state."""


class NotFoundError(FollowUpError):
    """Finding, obligation, or result not found."""


class ExpiredRequestError(FollowUpError):
    """Patient information request past due time."""


class DuplicateResponseError(FollowUpError):
    """Second active response when policy does not allow duplicates."""


class WithdrawnRequestError(FollowUpError):
    """Action blocked because the information request was withdrawn."""