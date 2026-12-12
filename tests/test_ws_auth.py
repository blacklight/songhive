"""Tests for the shared WebSocket authentication mixin."""

from typing import Optional

import pytest

from songhive.ws.auth import AuthenticatedWebSocket


class _FakeWebSocket(AuthenticatedWebSocket):
    """Minimal stand-in exposing the auth mixin without a Tornado handshake."""

    _auth_failures = {}

    def __init__(self) -> None:
        self.ws_connection = object()  # truthy: the mixin only closes when a connection exists
        self.closed: Optional[tuple] = None

    def close(self, code: int, reason: str) -> None:
        self.closed = (code, reason)


@pytest.mark.asyncio
async def test_reject_unauthenticated_backoff_is_capped(monkeypatch):
    """A client that never authenticates must not overflow the backoff sleep.

    Regression: ``2.0 ** (count - 2)`` overflowed once a stale client
    accumulated ~1074 consecutive failures, crashing the handler with
    ``OverflowError`` before the 4001 close frame could be sent.
    """
    handler = _FakeWebSocket()
    sleeps: list = []

    async def fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    monkeypatch.setattr("songhive.ws.auth.asyncio.sleep", fake_sleep)

    for _ in range(2000):
        await handler._reject_unauthenticated("192.0.2.1:abcdef0123456789")

    # First failure closes immediately (no sleep); the backoff then grows
    # 1s, 2s, ... and is capped at 30s instead of overflowing.
    assert sleeps[0] == 1.0
    assert sleeps[1] == 2.0
    assert max(sleeps) == 30.0
    assert handler.closed == (4001, "unauthenticated")
