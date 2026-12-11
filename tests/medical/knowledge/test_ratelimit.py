"""Token bucket timing with injectable clock."""

from __future__ import annotations

from src.medical.knowledge.ratelimit import RateLimiterRegistry, TokenBucket


def test_token_bucket_waits_when_depleted() -> None:
    t = {"now": 0.0}

    def clock() -> float:
        return t["now"]

    bucket = TokenBucket(rate_per_second=2.0, clock=clock)
    assert bucket.consume() == 0.0
    assert bucket.consume() == 0.0
    wait = bucket.consume()
    assert wait == 0.5
    t["now"] += 0.5
    assert bucket.consume() == 0.0


def test_registry_configures_per_source() -> None:
    clock_calls = {"n": 0}

    def clock() -> float:
        clock_calls["n"] += 1
        return float(clock_calls["n"])

    reg = RateLimiterRegistry(clock=clock)
    reg.configure("clinpgx", 2.0)
    reg.wait("clinpgx")
    reg.wait("clinpgx")
