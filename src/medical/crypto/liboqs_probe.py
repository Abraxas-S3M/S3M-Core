"""Probe liboqs availability for MEDX hybrid envelopes (no silent PQ claims)."""

from __future__ import annotations


def liboqs_available() -> bool:
    try:
        import oqs  # noqa: F401

        return True
    except ImportError:
        return False
