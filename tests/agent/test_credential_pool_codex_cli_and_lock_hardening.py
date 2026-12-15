"""Regression tests for CredentialPool Codex CLI recovery, borrowed-root lock ordering,
and lock-timeout resilience under burst fan-out (SS-5)."""

from __future__ import annotations

import base64
import json
import threading
import time
from contextlib import contextmanager

import pytest

from agent import credential_pool as CP
from agent.credential_pool import (
    AUTH_TYPE_OAUTH,
    STATUS_DEAD,
    STATUS_OK,
    CredentialPool,
    PooledCredential,
    load_pool,
)
from hermes_cli import auth as auth_mod
from hermes_cli import auth_codex


def _jwt(account: str, sub: str, exp: float) -> str:
    def seg(obj: dict) -> str:
        return base64.urlsafe_b64encode(json.dumps(obj).encode()).rstrip(b"=").decode()

    payload = {
        "exp": int(exp),
        "sub": sub,
        "https://api.openai.com/auth": {"chatgpt_account_id": account},
    }
    return f"{seg({'alg': 'none'})}.{seg(payload)}.sig"


def _iso(ts: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))


def _write_json(path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def test_codex_pool_refresh_recovers_from_codex_cli_rotation_instead_of_marking_dead(
    tmp_path, monkeypatch
):
    """When native codex CLI rotates ~/.codex/auth.json, CredentialPool must self-heal via
    _recover_codex_tokens_from_cli instead of wiping auth.json and marking the entry DEAD."""
    hermes_home = tmp_path / "hermes"
    codex_home = tmp_path / "codex"
    monkeypatch.setenv("HERMES_HOME", str(hermes_home))
    monkeypatch.setenv("CODEX_HOME", str(codex_home))
    monkeypatch.setattr("agent.credential_sources.adopt_external_logins_enabled", lambda: True)

    now = time.time()
    old_at = _jwt("acct-shared", "user-1", now - 60)
    new_at = _jwt("acct-shared", "user-1", now + 3600)

    _write_json(
        hermes_home / "auth.json",
        {
            "version": 1,
            "active_provider": "openai-codex",
            "providers": {
                "openai-codex": {
                    "tokens": {"access_token": old_at, "refresh_token": "rt-stale"},
                    "last_refresh": _iso(now - 7200),
                    "auth_mode": "chatgpt",
                }
            },
            "credential_pool": {
                "openai-codex": [
                    {
                        "id": "codex-1",
                        "label": "device_code",
                        "auth_type": "oauth",
                        "priority": 0,
                        "source": "device_code",
                        "access_token": old_at,
                        "refresh_token": "rt-stale",
                        "last_refresh": _iso(now - 7200),
                    }
                ]
            },
        },
    )
    _write_json(
        codex_home / "auth.json",
        {
            "tokens": {
                "access_token": new_at,
                "refresh_token": "rt-from-codex-cli",
                "last_refresh": _iso(now),
            }
        },
    )

    def _reused(_at, _rt):
        raise auth_mod.AuthError(
            "Your refresh token has already been used to generate a new access token.",
            provider="openai-codex",
            code="refresh_token_reused",
            relogin_required=True,
        )

    monkeypatch.setattr(auth_mod, "refresh_codex_oauth_pure", _reused)

    pool = load_pool("openai-codex")
    entry = pool.entries()[0]
    recovered = pool._refresh_entry(entry, force=True)

    assert recovered is not None
    assert recovered.access_token == new_at
    assert recovered.refresh_token == "rt-from-codex-cli"
    assert recovered.last_status == STATUS_OK

    on_disk = json.loads((hermes_home / "auth.json").read_text(encoding="utf-8"))
    assert on_disk["providers"]["openai-codex"]["tokens"]["refresh_token"] == "rt-from-codex-cli"
    assert on_disk["credential_pool"]["openai-codex"][0]["refresh_token"] == "rt-from-codex-cli"
    assert on_disk["credential_pool"]["openai-codex"][0]["last_status"] != STATUS_DEAD


def test_codex_pool_refresh_refuses_different_workspace_cli_tokens(tmp_path, monkeypatch):
    """Cross-workspace Codex CLI tokens must never silently overwrite a different Hermes account."""
    hermes_home = tmp_path / "hermes"
    codex_home = tmp_path / "codex"
    monkeypatch.setenv("HERMES_HOME", str(hermes_home))
    monkeypatch.setenv("CODEX_HOME", str(codex_home))
    monkeypatch.setattr("agent.credential_sources.adopt_external_logins_enabled", lambda: True)

    now = time.time()
    old_at = _jwt("acct-A", "user-A", now - 60)
    other_at = _jwt("acct-B", "user-B", now + 3600)

    _write_json(
        hermes_home / "auth.json",
        {
            "version": 1,
            "active_provider": "openai-codex",
            "providers": {
                "openai-codex": {
                    "tokens": {"access_token": old_at, "refresh_token": "rt-stale"},
                    "last_refresh": _iso(now - 7200),
                    "auth_mode": "chatgpt",
                }
            },
            "credential_pool": {
                "openai-codex": [
                    {
                        "id": "codex-1",
                        "label": "device_code",
                        "auth_type": "oauth",
                        "priority": 0,
                        "source": "device_code",
                        "access_token": old_at,
                        "refresh_token": "rt-stale",
                        "last_refresh": _iso(now - 7200),
                    }
                ]
            },
        },
    )
    _write_json(
        codex_home / "auth.json",
        {"tokens": {"access_token": other_at, "refresh_token": "rt-other-workspace"}},
    )

    def _reused(_at, _rt):
        raise auth_mod.AuthError(
            "refresh_token_reused",
            provider="openai-codex",
            code="refresh_token_reused",
            relogin_required=True,
        )

    monkeypatch.setattr(auth_mod, "refresh_codex_oauth_pure", _reused)

    pool = load_pool("openai-codex")
    result = pool._refresh_entry(pool.entries()[0], force=True)
    assert result is None


def test_borrowed_root_single_use_refresh_holds_global_root_lock_before_post(
    tmp_path, monkeypatch
):
    """Refreshing a borrowed root grant must hold BOTH the profile lock (outer) and the
    global-root auth.lock (inner) BEFORE the HTTP POST fires."""
    profile_path = tmp_path / "profiles" / "worker-a" / "auth.json"
    root_path = tmp_path / "root" / "auth.json"
    monkeypatch.setenv("HOME", str(tmp_path / "not-the-root"))
    monkeypatch.setattr(auth_mod, "_auth_file_path", lambda: profile_path)
    monkeypatch.setattr(auth_mod, "_global_auth_file_path", lambda: root_path)
    monkeypatch.setattr(CP, "_global_auth_file_path", lambda: root_path)

    now = time.time()
    old_at = _jwt("acct-root", "user-root", now - 60)
    new_at = _jwt("acct-root", "user-root", now + 3600)

    _write_json(profile_path, {"version": 1, "providers": {}, "credential_pool": {}})
    _write_json(
        root_path,
        {
            "version": 1,
            "active_provider": "openai-codex",
            "providers": {
                "openai-codex": {
                    "tokens": {"access_token": old_at, "refresh_token": "rt-1"},
                    "last_refresh": _iso(now - 7200),
                }
            },
            "credential_pool": {
                "openai-codex": [
                    {
                        "id": "root-codex",
                        "label": "device_code",
                        "auth_type": "oauth",
                        "priority": 0,
                        "source": "device_code",
                        "access_token": old_at,
                        "refresh_token": "rt-1",
                        "last_refresh": _iso(now - 7200),
                    }
                ]
            },
        },
    )

    observed_locks: list[tuple[int, int]] = []

    def _fake_refresh(_at, _rt):
        profile_depth = getattr(auth_mod._auth_lock_holder_for(profile_path), "depth", 0)
        root_depth = getattr(auth_mod._auth_lock_holder_for(root_path), "depth", 0)
        observed_locks.append((profile_depth, root_depth))
        return {"access_token": new_at, "refresh_token": "rt-2", "last_refresh": _iso(now)}

    monkeypatch.setattr(auth_mod, "refresh_codex_oauth_pure", _fake_refresh)

    pool = load_pool("openai-codex")
    assert "root-codex" in pool._borrowed_root_ids
    refreshed = pool._refresh_entry(pool.entries()[0], force=True)

    assert refreshed is not None and refreshed.refresh_token == "rt-2"
    assert observed_locks == [(1, 1)], f"expected both profile and root lock held during POST, got {observed_locks}"


def test_single_use_refresh_lock_timeout_does_not_raise_or_bench_entry(tmp_path, monkeypatch):
    """Under 16-32 worker bursts, a TimeoutError acquiring auth.lock must NOT escape uncaught
    and must NOT bench/exhaust the credential (mirrors Nous lock-timeout handling)."""
    hermes_home = tmp_path / "hermes"
    monkeypatch.setenv("HERMES_HOME", str(hermes_home))
    now = time.time()
    old_at = _jwt("acct-burst", "user-1", now + 3600)
    _write_json(
        hermes_home / "auth.json",
        {
            "version": 1,
            "providers": {
                "openai-codex": {
                    "tokens": {"access_token": old_at, "refresh_token": "rt-1"},
                    "last_refresh": _iso(now - 60),
                }
            },
        },
    )

    entry = PooledCredential(
        id="burst-1",
        provider="openai-codex",
        auth_type=AUTH_TYPE_OAUTH,
        access_token=old_at,
        refresh_token="rt-1",
        label="device_code",
        source="device_code",
        priority=0,
    )
    pool = CredentialPool.__new__(CredentialPool)
    pool._lock = threading.RLock()
    pool._entries = [entry]
    pool._active_leases = {}
    pool._current_id = None
    pool._max_concurrent = 2
    pool._unmatched_rotation_streak = 0
    pool._persisted_token_pairs = {}
    pool._borrowed_root_ids = set()
    pool.provider = "openai-codex"

    @contextmanager
    def _busy_lock(*_a, **_kw):
        raise TimeoutError("Timed out waiting for auth store lock")
        yield  # pragma: no cover

    monkeypatch.setattr(CP, "_auth_store_lock", _busy_lock)

    result = pool._refresh_entry(entry, force=True)
    assert result is entry
    assert pool._entries[0].last_status is None
