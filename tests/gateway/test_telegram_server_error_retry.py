"""Server replies use PTB retries; broken connections still use Hermes recovery."""

import asyncio
import sys
import time

import httpx
import pytest

from gateway.config import PlatformConfig


@pytest.fixture
def real_ptb(monkeypatch):
    # Gateway unit fixtures install PTB doubles before collection. Exercise the installed SDK here.
    for name in list(sys.modules):
        if name == "telegram" or name.startswith("telegram.") or name == "plugins.platforms.telegram.adapter":
            monkeypatch.delitem(sys.modules, name)
    pytest.importorskip("telegram")
    from plugins.platforms.telegram.adapter import TelegramAdapter
    from telegram.ext import Application
    from telegram.request import HTTPXRequest
    return TelegramAdapter, Application, HTTPXRequest


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", [502, 503, "connect"])
async def test_polling_retry_owner_matches_real_ptb_error(failure, real_ptb):
    TelegramAdapter, Application, HTTPXRequest = real_ptb
    adapter = TelegramAdapter(PlatformConfig(enabled=True, token="123:test-token"))
    polling_resumed = asyncio.Event()
    calls = 0

    async def endpoint(request):
        nonlocal calls
        method = request.url.path.rsplit("/", 1)[-1].lower()
        if method == "getme":
            return httpx.Response(200, json={"ok": True, "result": {
                "id": 123, "is_bot": True, "first_name": "Test", "username": "test_bot",
            }})
        if method == "getupdates":
            calls += 1
            if calls == 1:
                if failure == "connect":
                    raise httpx.ConnectError("test route unavailable", request=request)
                return httpx.Response(failure, json={"ok": False, "description": "Bad Gateway"})
            if calls == 3:
                # Entering another poll proves PTB parsed the preceding successful response.
                polling_resumed.set()
                await asyncio.Event().wait()
            return httpx.Response(200, json={"ok": True, "result": []})
        return httpx.Response(200, json={"ok": True, "result": True})

    general = HTTPXRequest(httpx_kwargs={"transport": httpx.MockTransport(endpoint)})
    updates = adapter._instrument_polling_request(
        HTTPXRequest(httpx_kwargs={"transport": httpx.MockTransport(endpoint)})
    )
    app = Application.builder().token("123:test-token").request(general).get_updates_request(updates).build()
    adapter._app = app
    adapter._bot = app.bot
    try:
        await app.initialize()
        await adapter._start_polling_mode(is_reconnect=True)
        await asyncio.wait_for(polling_resumed.wait(), timeout=3)
        assert adapter._polling_last_progress_monotonic is not None
        assert not adapter.has_fatal_error
        # HTTP replies already have a functioning retry owner. Transport failures still rebuild.
        assert adapter._recovery_in_flight() is (failure == "connect")
        assert app.updater.running
        if failure != "connect":
            # Native retries must not hide a consumer that subsequently stops making progress.
            from plugins.platforms.telegram.adapter import _POLLING_STALL_TIMEOUT
            adapter._polling_last_progress_monotonic = time.monotonic() - _POLLING_STALL_TIMEOUT - 1
            await adapter._check_polling_stall()
            recovery = adapter._polling_error_task
            assert recovery is not None
            await recovery
            assert adapter.has_fatal_error
    finally:
        await adapter.disconnect()
