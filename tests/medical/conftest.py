"""Shared MEDX pytest fixtures — default posture keeps model execution at zero calls."""

from __future__ import annotations

import logging
import socket
from typing import Any, Callable

from pathlib import Path

import pytest

from src.medical.knowledge.cache import KnowledgeCache
from src.medical.knowledge.config import load_knowledge_config
from src.medical.knowledge.egress import KnowledgeEgressClient
from src.medical.knowledge.registry import build_connectors
from src.medical.knowledge.service import KnowledgeService
from src.medical.task_router.execution import get_model_execution_gate
from tests.medical.knowledge.fixture_transport import FixtureKnowledgeTransport

_original_socket_connect: Callable[..., None] = socket.socket.connect  # type: ignore[assignment]
_original_create_connection: Callable[..., socket.socket] = socket.create_connection


def _host_from_connect_args(address: Any) -> str | None:
    if isinstance(address, tuple) and address:
        return str(address[0])
    if isinstance(address, str):
        return address
    return None


def _network_permitted_host(host: str | None) -> bool:
    if host is None:
        return True
    h = host.strip().lower()
    if not h:
        return True
    if h in {"127.0.0.0", "::1", "localhost"}:
        return True
    if h.startswith("127."):
        return True
    if h.startswith("::ffff:127."):
        return True
    return False


def _blocked_socket_connect(self: socket.socket, address: Any) -> None:
    host = _host_from_connect_args(address)
    if _network_permitted_host(host):
        return _original_socket_connect(self, address)
    label = host or repr(address)
    raise OSError(f"MEDX tests block outbound network (attempted connect to {label!r})")


def _blocked_create_connection(address: Any, *args: Any, **kwargs: Any) -> socket.socket:
    host = _host_from_connect_args(address)
    if not _network_permitted_host(host):
        label = host or repr(address)
        raise OSError(f"MEDX tests block outbound network (attempted create_connection to {label!r})")
    return _original_create_connection(address, *args, **kwargs)


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers",
        "allow_network: opt-in marker to permit outbound sockets (not used in MEDX suite)",
    )


@pytest.fixture(autouse=True)
def _medx_block_outbound_network(request: pytest.FixtureRequest) -> None:
    if request.node.get_closest_marker("allow_network") is not None:
        return
    socket.socket.connect = _blocked_socket_connect  # type: ignore[method-assign]
    socket.create_connection = _blocked_create_connection  # type: ignore[assignment]
    yield
    socket.socket.connect = _original_socket_connect  # type: ignore[method-assign]
    socket.create_connection = _original_create_connection  # type: ignore[assignment]


@pytest.fixture()
def knowledge_service(tmp_path: Path) -> KnowledgeService:
    platform = load_knowledge_config()
    transport = FixtureKnowledgeTransport()
    egress = KnowledgeEgressClient(platform.all_allowed_hosts, transport=transport)
    cache = KnowledgeCache(tmp_path / "knowledge_cache.db")
    connectors = build_connectors(platform=platform, egress=egress)
    return KnowledgeService(platform=platform, cache=cache, connectors=connectors)


@pytest.fixture(autouse=True)
def _medx_fixture_knowledge_service(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Recorded knowledge fixtures for grounding and connector calls under network block."""
    from src.medical.grounding.service import reset_grounding_service_for_tests
    from src.medical.knowledge.cache import KnowledgeCache
    from src.medical.knowledge.config import load_knowledge_config
    from src.medical.knowledge.egress import KnowledgeEgressClient
    from src.medical.knowledge.registry import build_connectors
    from src.medical.knowledge.service import KnowledgeService, reset_knowledge_service_for_tests
    from tests.medical.knowledge.fixture_transport import FixtureKnowledgeTransport

    reset_knowledge_service_for_tests()
    reset_grounding_service_for_tests()
    platform = load_knowledge_config()
    transport = FixtureKnowledgeTransport()
    egress = KnowledgeEgressClient(platform.all_allowed_hosts, transport=transport)
    cache = KnowledgeCache(tmp_path / "medx_knowledge_autouse.db")
    svc = KnowledgeService(
        platform=platform,
        cache=cache,
        connectors=build_connectors(platform=platform, egress=egress),
    )

    def _get() -> KnowledgeService:
        return svc

    monkeypatch.setattr("src.medical.knowledge.service.get_knowledge_service", _get)
    monkeypatch.setattr("src.medical.knowledge.get_knowledge_service", _get)
    yield
    reset_knowledge_service_for_tests()
    reset_grounding_service_for_tests()


@pytest.fixture(autouse=True)
def _reset_model_execution_gate() -> None:
    gate = get_model_execution_gate()
    gate.reset()
    yield
    assert gate.call_count == 0, (
        f"ModelExecutionGate recorded {gate.call_count} call(s): {gate.attempted_models()}"
    )


@pytest.fixture(scope="session", autouse=True)
def _medx_phi_free_log_session_guard() -> None:
    """Session guard: MEDX log lines must not retain scrubbed synthetic-PHI patterns after MX-43 filter."""
    from src.medical.security_events.bootstrap import install_security_telemetry
    from src.medical.security_events.phi_patterns import contains_unscrubbed_phi

    install_security_telemetry()
    violations: list[tuple[str, str]] = []

    class _PhiGuardHandler(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            msg = record.getMessage()
            for reason in contains_unscrubbed_phi(msg):
                violations.append((record.name, reason))

    handler = _PhiGuardHandler(level=logging.DEBUG)
    logging.getLogger().addHandler(handler)
    yield
    logging.getLogger().removeHandler(handler)
    if violations:
        sample = violations[:8]
        raise AssertionError(f"MEDX logs contained unscrubbed PHI patterns: {sample}")