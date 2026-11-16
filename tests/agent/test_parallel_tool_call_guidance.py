"""The parallel-tool-call guidance has to describe what the dispatcher does.

The block told every model that batched "read-only commands" run concurrently. The batch planner
treats ``terminal`` as a sequential barrier, so batched commands ran one after another, and the
shell-level way to overlap them (``a & b & wait``) is refused by the terminal tool's foreground guard.
These tests tie the wording to those two behaviours, so a change to either one flags the text.
"""

import json
from types import SimpleNamespace

from agent.prompt_builder import PARALLEL_TOOL_CALL_GUIDANCE
from agent.tool_dispatch_helpers import _plan_tool_batch_segments
from tools.terminal_tool_guards import _foreground_background_guidance


def _call(name, **args):
    return SimpleNamespace(function=SimpleNamespace(name=name, arguments=json.dumps(args)))


def _segment_kinds(calls):
    return [kind for kind, _calls in _plan_tool_batch_segments(calls)]


def test_concurrency_is_claimed_only_for_what_the_planner_runs_in_parallel(tmp_path):
    reads = [_call("read_file", path=str(tmp_path / f"{i}.txt")) for i in range(3)]
    fetches = [_call("web_search", query="a"), _call("web_extract", urls=["https://example.com"])]
    commands = [_call("terminal", command=f"sleep {i}") for i in range(3)]
    assert _segment_kinds(reads) == ["parallel"]
    assert _segment_kinds(fetches) == ["parallel"]
    assert _segment_kinds(commands) == ["sequential"]

    concurrent_claim, _, terminal_claim = PARALLEL_TOOL_CALL_GUIDANCE.partition("Terminal commands")
    assert "runs them concurrently" in concurrent_claim
    assert "command" not in concurrent_claim.lower()
    assert "one after another" in terminal_claim


def test_overlap_advice_is_something_the_terminal_tool_accepts():
    assert _foreground_background_guidance("sleep 4 & sleep 4 & wait"), "foreground & is expected to be refused"
    assert "`&` is refused" in PARALLEL_TOOL_CALL_GUIDANCE
    assert "background mode" in PARALLEL_TOOL_CALL_GUIDANCE
