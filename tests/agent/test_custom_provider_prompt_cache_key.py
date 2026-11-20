"""Per-provider ``prompt_cache_key: true`` opt-in.

A gateway such as OmniRoute partitions the upstream prompt cache by the body's
``prompt_cache_key``; without one it falls back to an account-wide key. The opt-in makes
Hermes send its content-addressed, per-conversation key to that route only.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest

from agent.chat_completion_helpers import build_api_kwargs
from hermes_cli.config_providers import _normalize_custom_provider_entry
from run_agent import AIAgent

_MSGS = [{"role": "system", "content": "You are terse."}, {"role": "user", "content": "hello"}]
_BASE = "http://127.0.0.1:8000/v1"


def _agent(session_id, provider="omni"):
    # The CLI resolves a named entry to provider "custom" (profile path); "omni" exercises the legacy path.
    return AIAgent(
        api_key="test-key", base_url=_BASE, model="vendor/example-model", provider=provider,
        api_mode="chat_completions", quiet_mode=True, skip_context_files=True, skip_memory=True,
        session_id=session_id,
    )


def _providers(opt_in):
    entry = {"name": "omni", "provider_key": "omni", "base_url": _BASE}
    if opt_in is not None:
        entry["prompt_cache_key"] = opt_in
    return patch("hermes_cli.config.get_compatible_custom_providers", return_value=[entry])


@pytest.mark.parametrize("provider", ["omni", "custom"])
def test_opted_in_route_sends_one_key_per_conversation(provider):
    with _providers(True):
        a1 = build_api_kwargs(_agent("sess-A", provider), _MSGS)["prompt_cache_key"]
        a2 = build_api_kwargs(_agent("sess-A", provider), _MSGS)["prompt_cache_key"]
        b = build_api_kwargs(_agent("sess-B", provider), _MSGS)["prompt_cache_key"]
    assert a1 == a2
    assert a1 != b
    assert len(a1) <= 64


@pytest.mark.parametrize("provider", ["omni", "custom"])
def test_route_without_opt_in_sends_no_key(provider):
    for opt_in in (None, False, "yes"):
        with _providers(opt_in):
            assert "prompt_cache_key" not in build_api_kwargs(_agent("sess-A", provider), _MSGS)


def test_normalization_keeps_only_a_boolean_opt_in():
    kept = _normalize_custom_provider_entry({"name": "omni", "base_url": _BASE, "promptCacheKey": True})
    assert kept["prompt_cache_key"] is True
    dropped = _normalize_custom_provider_entry({"name": "omni", "base_url": _BASE, "prompt_cache_key": "true"})
    assert "prompt_cache_key" not in dropped
