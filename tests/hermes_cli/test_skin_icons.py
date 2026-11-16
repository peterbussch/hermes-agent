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


class TestStatusBar:
    @staticmethod
    def _bar_text(yolo=True):
        from datetime import datetime
        from cli import HermesCLI
        cli_obj = HermesCLI.__new__(HermesCLI)
        cli_obj.model = "anthropic/claude-sonnet-4-20250514"
        cli_obj.session_start = datetime.now()
        cli_obj.conversation_history = []
        cli_obj.agent = None
        snapshot = cli_obj._get_status_bar_snapshot()
        snapshot.update(compressions=2, active_background_tasks=1, active_background_processes=1,
                        active_background_subagents=1, cache_hit_pct=50.0, context_percent=50)
        segs = cli_obj._status_bar_segments(snapshot, 120, None, yolo, styled=True)
        return "".join(t for seg in segs for _, t in seg), cli_obj

    def test_default_fragments_keep_the_stock_symbols(self):
        text, cli_obj = self._bar_text()
        for fragment in (" ☤ ", "◎ 50.0%", "🗜️ 2", "▶ 1", "⚙ 1", "⛓ 1", "⚠ YOLO"):
            assert fragment in text
        assert cli_obj._build_context_bar(50) == "[█████░░░░░]"
        assert cli_obj._format_prompt_elapsed(None, 0.0) == "⏲ 0s"

    def test_skin_slots_replace_the_status_bar_symbols(self):
        _use_skin(icons={"brand": "▌", "cache": "◇", "compressions": "≋", "bg_tasks": "▸",
                         "bg_processes": "≡", "bg_subagents": "»", "yolo": "△",
                         "context_fill": "▰", "context_empty": "▱", "elapsed_idle": "◷"})
        text, cli_obj = self._bar_text()
        for fragment in (" ▌ ", "◇ 50.0%", "≋ 2", "▸ 1", "≡ 1", "» 1", "△ YOLO"):
            assert fragment in text
        assert not set("☤◎🗜▶⚙⛓⚠") & set(text)
        assert cli_obj._build_context_bar(50) == "[▰▰▰▰▰▱▱▱▱▱]"
        assert cli_obj._format_prompt_elapsed(None, 0.0) == "◷ 0s"


class TestNotices:
    def test_compaction_notices_print_unchanged_by_default(self):
        from agent.conversation_compression import (
            COMPACTION_DONE_STATUS, COMPACTION_STATUS, IDLE_COMPACTION_STATUS_TEMPLATE,
            PREFLIGHT_COMPRESSION_STATUS_TEMPLATE)
        lines = [COMPACTION_STATUS, COMPACTION_DONE_STATUS,
                 IDLE_COMPACTION_STATUS_TEMPLATE.format(idle_seconds=5, tokens=10),
                 PREFLIGHT_COMPRESSION_STATUS_TEMPLATE.format(tokens=10, threshold=5)]
        for skin in skin_engine._BUILTIN_SKINS:
            skin_engine.set_active_skin(skin)
            assert [skin_engine.skin_notice(line) for line in lines] == lines

    def test_skin_slots_replace_the_leading_notice_symbol_only(self):
        from agent.conversation_compression import (
            COMPACTION_DONE_STATUS, COMPACTION_STATUS, IDLE_COMPACTION_STATUS_TEMPLATE,
            PREFLIGHT_COMPRESSION_STATUS_TEMPLATE)
        _use_skin(icons={"compaction": "≋", "done": "✓", "compaction_idle": "◌",
                         "compaction_preflight": "⇊", "warning": "△", "goal_paused": "■"})
        notice = skin_engine.skin_notice
        assert notice(COMPACTION_STATUS) == "≋" + COMPACTION_STATUS[len("🗜️"):]
        assert notice(COMPACTION_DONE_STATUS) == COMPACTION_DONE_STATUS
        assert notice(IDLE_COMPACTION_STATUS_TEMPLATE.format(idle_seconds=5, tokens=10)).startswith("◌ Resumed")
        assert notice(PREFLIGHT_COMPRESSION_STATUS_TEMPLATE.format(tokens=10, threshold=5)).startswith("⇊ ")
        # Bare and variation-selector forms, after indentation and colour codes.
        assert notice("  ⚠️  Retrying") == "  △  Retrying"
        assert notice("\x1b[2m⚠ low disk") == "\x1b[2m△ low disk"
        assert notice("  ⏸ Goal paused") == "  ■ Goal paused"
        # Mid-line symbols and unset slots are left alone.
        assert notice("disk ⚠ low") == "disk ⚠ low"
        assert notice("❌ failed") == "❌ failed"

    def test_cli_status_printer_applies_the_skin(self, monkeypatch):
        import cli
        from cli import HermesCLI
        printed = []
        monkeypatch.setattr(cli, "_cprint", printed.append)
        _use_skin(icons={"compaction": "≋"})
        cli_obj = HermesCLI.__new__(HermesCLI)
        from agent.conversation_compression import COMPACTION_STATUS
        cli_obj._agent_status_print(COMPACTION_STATUS)
        assert printed and printed[0].startswith("≋ Compacting context")


class TestPromptStates:
    @staticmethod
    def _prompt_icon(**state):
        from tests.hermes_cli.test_cli_skin_integration import _make_cli_stub
        cli_obj = _make_cli_stub()
        for key, value in state.items():
            setattr(cli_obj, key, value)
        return cli_obj._get_tui_prompt_fragments()[0][1].split()[0]

    def test_states_keep_stock_symbols_by_default(self):
        assert self._prompt_icon(_sudo_state={"x": 1}) == "🔐"
        assert self._prompt_icon(_agent_running=True) == "☤"
        assert self._prompt_icon(_approval_state={"x": 1}) == "⚠"

    def test_states_take_skin_slots(self):
        _use_skin(icons={"auth": "◈", "brand": "▐", "approval": "▲"})
        assert self._prompt_icon(_sudo_state={"x": 1}) == "◈"
        assert self._prompt_icon(_agent_running=True) == "▐"
        assert self._prompt_icon(_approval_state={"x": 1}) == "▲"
