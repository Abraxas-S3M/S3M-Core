"""Adapter registry status — staged integration flags."""

from __future__ import annotations

from src.medical.adapters.registry import adapter_status_map


def test_adapter_status_map_no_name_error() -> None:
    statuses = adapter_status_map()
    assert "medplum" in statuses
    assert statuses["medplum"]["auto_execute"] is False
    assert statuses["medplum"]["integrated"] is True
