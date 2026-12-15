"""Regression tests for gateway WebSocket exception wrapping, open_timeout configurability,
and default SQLite WAL lock retry count (F-4)."""

from __future__ import annotations

import asyncio
import sqlite3
from contextlib import asynccontextmanager

import pytest
from websockets.exceptions import InvalidHandshake

import sqlite_support
from hermes_cli import gateway_client, sqlite_util


def test_connect_gateway_wraps_websocket_exception_and_honors_open_timeout(monkeypatch):
    captured: list[dict] = []

    @asynccontextmanager
    async def _failing_connect(url, **kwargs):
        captured.append({"url": url, **kwargs})
        raise InvalidHandshake("event loop saturated")
        yield  # pragma: no cover

    monkeypatch.setenv("HERMES_TUI_GATEWAY_URL", "ws://127.0.0.1:9999/ws")
    monkeypatch.delenv("HERMES_GATEWAY_OPEN_TIMEOUT", raising=False)
    monkeypatch.setattr("websockets.asyncio.client.connect", _failing_connect)

    async def _dial(open_timeout=None):
        async with gateway_client.connect_gateway(open_timeout=open_timeout):
            pass

    with pytest.raises(gateway_client.GatewayClientError, match="Gateway connection failed"):
        asyncio.run(_dial())
    assert captured[-1]["open_timeout"] == 20.0

    monkeypatch.setenv("HERMES_GATEWAY_OPEN_TIMEOUT", "35")
    with pytest.raises(gateway_client.GatewayClientError):
        asyncio.run(_dial())
    assert captured[-1]["open_timeout"] == 35.0

    with pytest.raises(gateway_client.GatewayClientError):
        asyncio.run(_dial(open_timeout=12.5))
    assert captured[-1]["open_timeout"] == 12.5


@pytest.mark.parametrize("mod", [sqlite_support, sqlite_util])
def test_open_db_retries_wal_database_is_locked_by_default(monkeypatch, tmp_path, mod):
    """Default wal_lock_retries=4 must actually retry transient WAL lock contention."""
    real_apply = sqlite_support.apply_wal_with_fallback
    calls = 0

    def _flaky_wal(conn, *, db_label):
        nonlocal calls
        calls += 1
        if calls < 3:
            raise sqlite3.OperationalError("database is locked")
        return real_apply(conn, db_label=db_label)

    monkeypatch.setattr(sqlite_support, "apply_wal_with_fallback", _flaky_wal)
    monkeypatch.setattr(mod.time, "sleep", lambda _s: None)

    conn = mod.open_db(tmp_path / f"{mod.__name__}.db", db_label="test.db")
    try:
        assert calls == 3
        assert conn.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
    finally:
        conn.close()
