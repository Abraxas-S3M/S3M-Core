"""Hash-chained platform audit read API support (MX-55)."""

from src.medical.platform_audit.query import PlatformAuditQueryService, get_platform_audit_query_service

__all__ = ["PlatformAuditQueryService", "get_platform_audit_query_service"]
