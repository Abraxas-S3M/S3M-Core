"""Sovereign Nine routing respects fleet gates and Cortex admission."""

from __future__ import annotations

import os

from src.integrations.sovereign_nine.routing import resolve_sovereign_route
from src.integrations.sovereign_nine.flags import ROUTING_FLAG


def test_routing_disabled_without_env(monkeypatch) -> None:
    monkeypatch.delenv(ROUTING_FLAG, raising=False)
    route = resolve_sovereign_route(surface="s3m_applications", logical_role="coding_agent")
    assert route.routable is False
    assert route.denial_reason == "sovereign_nine_routing_disabled"


def test_routing_still_denied_when_engine_quarantined(monkeypatch) -> None:
    monkeypatch.setenv(ROUTING_FLAG, "1")
    route = resolve_sovereign_route(surface="s3m_applications", logical_role="coding_agent")
    assert route.routable is False
    assert route.backing_engine_id == "mistral"
    assert "admission" in route.denial_reason or route.denial_reason == "engine_not_routable"