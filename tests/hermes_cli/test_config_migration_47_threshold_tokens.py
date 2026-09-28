"""Migration 46→47: the seeded ``compression.threshold_tokens: 256000`` is removed.

The template seeder and ``hermes doctor --fix`` copied the briefly shipped 256K default into
config.yaml, where it reads as a user choice and keeps capping large windows at 256K after the
default went back to null. Only that exact value is dropped; any other cap and an explicit null
are the user's.
"""

import os
from unittest.mock import patch

import pytest
import yaml

from hermes_cli.config_defaults import DEFAULT_CONFIG


def _migrate(tmp_path, compression):
    from hermes_cli.config_migrations import run_migrations

    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump({"_config_version": 46, "compression": compression}), encoding="utf-8")
    results = {"env_added": [], "config_added": [], "warnings": []}
    with patch.dict(os.environ, {"HERMES_HOME": str(tmp_path)}):
        run_migrations(46, results, quiet=True)
    return yaml.safe_load(path.read_text(encoding="utf-8"))["compression"]


def test_the_seeded_default_is_removed_and_the_ratio_decides(tmp_path):
    compression = _migrate(tmp_path, {"threshold": 0.5, "threshold_tokens": 256000})
    assert "threshold_tokens" not in compression
    assert compression["threshold"] == 0.5
    assert DEFAULT_CONFIG["compression"]["threshold_tokens"] is None


@pytest.mark.parametrize("value", [450000, 200000, None])
def test_a_cap_the_user_chose_is_kept(tmp_path, value):
    assert _migrate(tmp_path, {"threshold_tokens": value})["threshold_tokens"] == value
