"""Export workflow failures — mission control prefers explicit denial over silent drops."""


class FollowUpExportError(Exception):
    """Base error for follow-up summary export."""


class DestinationError(FollowUpExportError):
    pass


class DraftNotFoundError(FollowUpExportError):
    pass


class ApprovalInvalidError(FollowUpExportError):
    pass


class ApprovalStaleError(FollowUpExportError):
    """Source or access changed after approval — pending send must not proceed."""


class DeliveryNotFoundError(FollowUpExportError):
    pass


class IdempotencyConflictError(FollowUpExportError):
    pass


class UnauthorizedExportError(FollowUpExportError):
    pass


class ReceiverError(FollowUpExportError):
    pass