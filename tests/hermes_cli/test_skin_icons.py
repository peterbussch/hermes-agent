"""Skin ``icons`` slots and per-tool ``tool_emojis`` reach the symbols Hermes used to hard-code."""

import pytest

from hermes_cli import skin_engine


@pytest.fixture(autouse=True)
def reset_skin_state():
    skin_engine._active_skin = None
    skin_engine._active_skin_name = "default"
    yield
    skin_engine._active_skin = None
    skin_engine._active_skin_name = "default"


def _use_skin(**sections):
    skin_engine._active_skin = skin_engine._build_skin_config({"name": "test", **sections})


def test_builtin_skins_set_no_icons_and_every_slot_has_a_default():
    for name in skin_engine._BUILTIN_SKINS:
        skin = skin_engine.load_skin(name)
        assert skin.icons == {}
        for slot, stock in skin_engine.ICON_DEFAULTS.items():
            assert skin.get_icon(slot) == stock


def test_unknown_and_invalid_slots_are_ignored():
    _use_skin(icons={"no_such_slot": "x", "warning": 5, "cache": "", "brand": "▌"})
    skin = skin_engine.get_active_skin()
    assert skin.icons == {"brand": "▌"}
    assert skin_engine.get_active_icon("brand") == "▌"
    assert skin_engine.get_active_icon("cache") == skin_engine.ICON_DEFAULTS["cache"]


class TestToolRows:
    def test_default_rows_match_the_stock_renderers(self):
        from agent.display import _CUTE_LINES, get_cute_tool_message
        args = {"path": "/tmp/a.py", "command": "ls", "query": "q"}
        for tool in ("write_file", "terminal", "read_file", "patch", "web_search"):
            expected = f"{_CUTE_LINES[tool](args, None)}  1.0s"
            assert get_cute_tool_message(tool, args, 1.0) == expected

    def test_tool_emojis_replace_the_row_symbol_and_keep_the_verb_column(self):
        from agent.display import get_cute_tool_message
        stock = [get_cute_tool_message(t, {"path": "x"}, 1.0) for t in ("read_file", "write_file")]
        _use_skin(tool_emojis={"read_file": "▸", "write_file": "◆"})
        skinned = [get_cute_tool_message(t, {"path": "x"}, 1.0) for t in ("read_file", "write_file")]
        assert skinned[0].startswith("┊ ▸ ") and skinned[1].startswith("┊ ◆ ")
        # A 1-cell symbol is padded so the verb lands in the column the 2-cell stock emoji gave it.
        from wcwidth import wcswidth
        read_before, read_after = stock[0], skinned[0]
        assert wcswidth(read_after[:read_after.index("read")]) == wcswidth(read_before[:read_before.index("read")])
        assert skinned[1].split()[2] == "write"

    def test_unknown_tool_uses_the_tool_default_slot(self):
        from agent.display import get_cute_tool_message
        assert get_cute_tool_message("mystery", {}, 1.0).startswith("┊ ⚡ mystery")
        _use_skin(icons={"tool_default": "·"})
        assert get_cute_tool_message("mystery", {}, 1.0).startswith("┊ ·  mystery")
