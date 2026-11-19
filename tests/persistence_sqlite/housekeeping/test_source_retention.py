"""Regression for #110589: per-source retention (``sessions.source_retention_days``) only tightens the global policy."""

import time

import pytest

import session_retention
from persistence.sqlite.conversation._store.sessions import (
    create_session, end_session, get_session, set_session_pinned,
)


@pytest.fixture
def store(backend, scope_a):
    return backend.open(scope_a)


@pytest.fixture
def db(store):
    return store.holder()


@pytest.fixture
def maintain(backend, scope_a, tmp_path):
    admin = backend.open_store_admin(scope_a, read_only=False)

    def run(store, **kwargs):
        kwargs.setdefault("min_interval_hours", 0)
        return session_retention.run_auto_prune_and_vacuum(
            store, admin, store_home=scope_a.profile_dir, media_root=str(tmp_path / "media"), **kwargs)
    return run


def _seed(db, sid, source, age_days, *, ended=True):
    create_session(db, sid, source=source)
    if ended:
        end_session(db, sid, "done")
    old = time.time() - age_days * 86400
    db._write_sql(
        "UPDATE sessions SET started_at = ?, last_activity_at = ?, ended_at = ? WHERE id = ?",
        (old, old, old if ended else None, sid))


def test_automation_overrides_preserve_interactive_and_recent_history(store, db, maintain):
    for source in ("cron", "subagent", "oneshot"):
        _seed(db, source + "-old", source, 60)
        _seed(db, source + "-recent", source, 10)
    for source in ("cli", "telegram"):
        _seed(db, source, source, 60)
    _seed(db, "global-old", "telegram", 200)

    result = maintain(store, retention_days=90, vacuum=False,
                      source_retention_days={"cron": 14, "subagent": 14, "oneshot": 14})

    assert "error" not in result
    assert result["pruned"] == 4
    for source in ("cron", "subagent", "oneshot"):
        assert get_session(db, source + "-old") is None
        assert get_session(db, source + "-recent") is not None
    assert get_session(db, "global-old") is None
    assert all(get_session(db, source) is not None for source in ("cli", "telegram"))


def test_shorter_orphan_window_closes_only_state_owned_sources(store, db, maintain):
    for source in ("oneshot", "subagent", "telegram", "tui", "desktop"):
        _seed(db, source, source, 20, ended=False)
    _seed(db, "pinned", "oneshot", 20, ended=False)
    set_session_pinned(db, "pinned", True)
    overrides = {source: 14 for source in ("oneshot", "subagent", "telegram", "tui", "desktop")}

    result = maintain(store, retention_days=90, vacuum=False, source_retention_days=overrides)

    assert "error" not in result
    assert result["closed"] == 2
    assert result["pruned"] == 0
    for source in ("oneshot", "subagent"):
        row = get_session(db, source)
        assert row["ended_at"] is not None
        assert row["end_reason"] == "startup_orphan_reap"
    for source in ("telegram", "tui", "desktop", "pinned"):
        assert get_session(db, source)["ended_at"] is None
    again = maintain(store, retention_days=90, vacuum=False, source_retention_days=overrides)
    assert again["pruned"] == 0, "newly closed rows get a full retention window"


def test_override_only_deletions_reach_vacuum_gate(store, db, maintain):
    _seed(db, "old", "cron", 60)
    result = maintain(store, retention_days=90, source_retention_days={"cron": 14})
    assert "error" not in result
    assert result["pruned"] == 1
    assert "freelist_ratio" in result


def test_invalid_maps_leave_global_behavior_unchanged(store, db, maintain):
    _seed(db, "old", "cron", 60)
    _seed(db, "open", "cron", 20, ended=False)
    baseline = maintain(store, retention_days=90, vacuum=False)
    for raw in ({"cron": True}, {"cron": "banana"}, {"cron": "14"}, {"cron": -1},
                {"cron": float("inf")}, {"cron": float("nan")}, {"": 14, 1: 14},
                "banana", None):
        result = maintain(store, retention_days=90, vacuum=False, source_retention_days=raw)
        assert result == baseline
        assert get_session(db, "old") is not None
        assert get_session(db, "open")["ended_at"] is None


def test_overrides_never_extend_retention_or_enable_zero_day_sweep(store, db, maintain):
    _seed(db, "old", "cron", 100)
    _seed(db, "recent", "cron", 60)
    result = maintain(store, retention_days=90, vacuum=False, source_retention_days={"cron": 120})

    assert "error" not in result
    assert get_session(db, "old") is None
    assert get_session(db, "recent") is not None

    _seed(db, "open", "oneshot", 100, ended=False)
    result = maintain(store, retention_days=0, vacuum=False, source_retention_days={"cron": 14})

    assert "error" not in result
    assert result["closed"] == 0
    assert get_session(db, "open")["ended_at"] is None
