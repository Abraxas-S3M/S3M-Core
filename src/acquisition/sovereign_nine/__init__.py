"""S3M Sovereign Nine acquisition and active-integration staging (inference gated)."""

from src.acquisition.sovereign_nine.preflight import run_sovereign_nine_preflight

__all__ = ["run_sovereign_nine_preflight"]