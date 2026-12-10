"""MEDX access lifecycle — versioned grants and fail-closed authorization decisions."""

from src.medical.access_lifecycle.models import AccessAuthorizationError
from src.medical.access_lifecycle.service import get_medx_access_lifecycle_service

__all__ = ["AccessAuthorizationError", "get_medx_access_lifecycle_service"]