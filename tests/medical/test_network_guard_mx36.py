"""MX-36 — autouse socket guard blocks public hosts and permits loopback."""

from __future__ import annotations

import socket


def test_network_guard_blocks_public_host() -> None:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        try:
            sock.connect(("example.com", 443))
        except OSError as exc:
            msg = str(exc).lower()
            assert "block outbound network" in msg
            assert "attempted connect" in msg
        else:
            raise AssertionError("expected outbound connect to be blocked")
    finally:
        sock.close()


def test_network_guard_allows_loopback() -> None:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        try:
            sock.connect(("127.0.0.1", 9))
        except OSError as exc:
            # Refused or reset is fine — guard only blocks non-loopback egress.
            assert "block outbound network" not in str(exc).lower()
        else:
            sock.close()
            return
    finally:
        sock.close()
