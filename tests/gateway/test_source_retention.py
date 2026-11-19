"""Regression for #110589: housekeeping forwards each profile's source retention."""

from pathlib import Path


def test_housekeeping_passes_profile_retention_to_the_prune(tmp_path, monkeypatch):
    import session_retention
    from gateway.run import _housekeeping_state_db_maintenance
    from hermes_constants import reset_hermes_home_override, set_hermes_home_override

    home_a = tmp_path / "a"
    home_b = tmp_path / "b"
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setenv("HERMES_HOME", str(home_a))
    for home, days in ((home_a, 14), (home_b, 70)):
        home.mkdir()
        (home / "config.yaml").write_text(
            "sessions:\n  auto_prune: true\n  retention_days: 90\n"
            "  min_interval_hours: 0\n  vacuum_after_prune: false\n"
            f"  source_retention_days: {{cron: {days}}}\n")

    forwarded = []
    real = session_retention.run_auto_prune_and_vacuum

    def run_maintenance(*args, **kwargs):
        forwarded.append((kwargs.get("retention_days"), kwargs.get("source_retention_days")))
        return real(*args, **kwargs)

    monkeypatch.setattr(session_retention, "run_auto_prune_and_vacuum", run_maintenance)
    for home, days in ((home_a, 14), (home_b, 70), (home_a, 14)):
        token = set_hermes_home_override(home)
        try:
            _housekeeping_state_db_maintenance()
        finally:
            reset_hermes_home_override(token)
    assert forwarded == [(90, {"cron": 14}), (90, {"cron": 70}), (90, {"cron": 14})]
