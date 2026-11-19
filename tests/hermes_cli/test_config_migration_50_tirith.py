"""Config v50: the bundled tirith scanner left Hermes."""

import hermes_yaml as yaml


class TestRetiredTirithKeys:
    def test_v50_drops_tirith_keys_and_enables_nothing(self, tmp_path, monkeypatch):
        """The scanner left core: its keys are dropped, sibling security settings survive, and no
        plugin is enabled in its place."""
        from hermes_cli.config import DEFAULT_CONFIG
        from hermes_cli.config_migrations import run_migrations

        config_path = tmp_path / "config.yaml"
        config_path.write_text(yaml.safe_dump({
            "_config_version": 49,
            "security": {"redact_secrets": True, "tirith_enabled": True, "tirith_fail_open": False},
        }), encoding="utf-8")
        monkeypatch.setenv("HERMES_HOME", str(tmp_path))
        run_migrations(49, {"env_added": [], "config_added": [], "warnings": []}, quiet=True)
        raw = yaml.safe_load(config_path.read_text(encoding="utf-8"))
        assert raw["security"] == {"redact_secrets": True}
        assert not (raw.get("plugins") or {}).get("enabled")
        assert not any(key.startswith("tirith") for key in DEFAULT_CONFIG["security"])

    def test_v50_drops_an_emptied_security_section_that_carried_a_comment(self, tmp_path, monkeypatch):
        """A profile whose only security key was tirith_fail_open, under a comment line, must still parse
        after the migration: writing the emptied section back left `{}` at column 0 under the comment."""
        from hermes_cli.config_migrations import run_migrations

        config_path = tmp_path / "config.yaml"
        config_path.write_text(
            "_config_version: 49\n"
            "display:\n  skin: romulan\n"
            "security:\n  # fail-closed on purpose\n  tirith_fail_open: false\n"
            "approvals:\n  deny:\n  - 'diskutil *erase*'\n",
            encoding="utf-8")
        monkeypatch.setenv("HERMES_HOME", str(tmp_path))
        run_migrations(49, {"env_added": [], "config_added": [], "warnings": []}, quiet=True)
        raw = yaml.safe_load(config_path.read_text(encoding="utf-8"))
        assert "security" not in raw
        assert raw["display"] == {"skin": "romulan"}
        assert raw["approvals"]["deny"] == ["diskutil *erase*"]
