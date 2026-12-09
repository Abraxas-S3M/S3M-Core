"""MEDX Patient Evidence Twin repository errors — fail closed on auth and consistency."""

from __future__ import annotations


class MedxPetError(Exception):
    """Base error for durable evidence operations."""

    code: str = "medx_pet_error"

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        if code:
            self.code = code


class MedxPetNotFoundError(MedxPetError):
    code = "not_found"


class MedxPetForbiddenError(MedxPetError):
    code = "forbidden"


class MedxPetConflictError(MedxPetError):
    code = "conflict"


class MedxPetStaleWriteError(MedxPetError):
    code = "stale_write"


class MedxPetValidationError(MedxPetError):
    code = "validation_error"