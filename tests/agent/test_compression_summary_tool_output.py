"""The summarizer is shown the tool output a compaction drops.

Compaction stubs old tool results (phase-1 prune in the head and part of the tail; lean demotion of
stale tail results after the summary), the summarizer reads only the window, and the serializer cuts
each window result to 6,000 characters. A fact the agent read in a tool result and never restated was
therefore in neither the summary nor the retained messages. The request is role-typed: instructions,
then the turns as their own messages, then the closing user message. Contract:

(a) a fact present only in a tool result that this compaction replaces with a stub reaches the
    summarizer prompt, wherever the result sits (head, summarized middle, retained tail);
(b) the summarizer input stays within the bound derived from the summary model's own window;
(c) the messages that come out of compress() are the same with the feature on or off, apart from
    the summary text: nothing kept verbatim changes;
(d) with the ratio at 0, or the summary model's window unknown, the prompt is the default one: window
    results as the serializer cuts them and no output from rows outside the window.
"""

import json
import re
from unittest.mock import MagicMock, patch

import pytest

from agent.compression_marker import _COMPRESSION_MARKER_PREFIX
from agent.context_compressor import ContextCompressor
from agent.context_compressor_tool_output import SUMMARY_TOOL_OUTPUT_MAX_CHARS, SUMMARY_TOOL_OUTPUT_NOTE

SUMMARY_BODY = "## Historical Task Snapshot\nUser asked: 'audit the logs'\n\n## Goal\nAudit the station logs.\n"
RESULT_CHARS = 12_000


def _compressor(*, summary_window=200_000, ratio=0.25, main_window=200_000, **overrides):
    kwargs = dict(
        model="test/model", threshold_percent=0.85, protect_first_n=3, protect_last_n=20, quiet_mode=True,
        tail_mode="lean", summary_tool_output_ratio=ratio,
    )
    kwargs.update(overrides)
    with patch("agent.context_compressor.get_model_context_length", return_value=main_window):
        c = ContextCompressor(**kwargs)
        _ = c.context_length
    c._session_id = "sess-tool-output"
    # What the feasibility probe installs at session start.
    c._summary_context_length = summary_window
    return c


def _fact(i):
    return f"NOTE-{i:02d}: cabinet {i} is on shelf Q-{1000 + i * 7}"


def _result(i, chars=RESULT_CHARS):
    """A tool result whose only interesting line sits past the serializer's 4,000-char head."""
    line = f"2026-07-01 | reading {i} nominal | ticket T-{i:05d}\n"
    half = line * (chars // (2 * len(line)))
    return half + _fact(i) + "\n" + half


def _transcript(rounds=16, chars=RESULT_CHARS):
    messages = [{"role": "user", "content": "audit the logs, one file per call"}]
    for i in range(rounds):
        call_id = f"call_{i}"
        messages.append({
            "role": "assistant", "content": "",
            "tool_calls": [{"id": call_id, "type": "function", "function": {
                "name": "read_file", "arguments": json.dumps({"path": f"/logs/station_{i:02d}.txt"})}}],
        })
        messages.append({"role": "tool", "tool_call_id": call_id, "tool_name": "read_file", "content": _result(i, chars)})
    messages.append({"role": "assistant", "content": "table of offsets"})
    messages.append({"role": "user", "content": "continue with the next step"})
    return messages


def _response(text=SUMMARY_BODY):
    resp = MagicMock()
    resp.choices = [MagicMock()]
    resp.choices[0].message = MagicMock()
    resp.choices[0].message.content = text
    return resp


def _compress(compressor, messages):
    """Run compress(); return ``(compressed, summarizer_request)``."""
    with patch("agent.context_compressor.call_llm", return_value=_response()) as call:
        compressed = compressor.compress(messages, current_tokens=150_000)
    assert call.call_count == 1
    return compressed, call.call_args.kwargs["messages"]


def _text(request):
    """Every text the summarizer request carries."""
    return "\n\n".join(m["content"] for m in request if isinstance(m.get("content"), str))


def _turns_block(request):
    """The turns the summarizer is given (the typed messages between its instructions and the closing user
    message), without the fixed text around them."""
    return "\n\n".join(
        m["content"] for m in request[1:-1] if isinstance(m.get("content"), str)
    ).replace(SUMMARY_TOOL_OUTPUT_NOTE, "").strip()


def _without_archive_names(messages):
    """Stubs name a timestamped archive file; two runs differ only in that name."""
    return json.loads(re.sub(r"cache/pruned/[^\"\s]+", "cache/pruned/<archive>", json.dumps(messages)))


def _stubbed_rounds(compressed, rounds):
    """Rounds whose tool result did not survive verbatim."""
    kept = {m["tool_call_id"] for m in compressed if m.get("role") == "tool" and len(m["content"]) > 1_000}
    return [i for i in range(rounds) if f"call_{i}" not in kept]


def test_facts_from_every_dropped_tool_result_reach_the_summarizer():
    # 5K-char results: the lean tail holds more than its six verbatim tool rounds, so it demotes some.
    rounds = 30
    compressed, prompt = _compress(_compressor(), _transcript(rounds, chars=5_000))
    dropped = _stubbed_rounds(compressed, rounds)
    still_called = {
        tc["id"] for m in compressed if m.get("role") == "assistant" for tc in m.get("tool_calls") or []
    }
    # The fixture must exercise all three places a result is dropped from.
    retained_stub_rounds = [i for i in dropped if f"call_{i}" in still_called]
    assert 0 in retained_stub_rounds, "head result should be stubbed in place"
    assert any(i > 0 for i in retained_stub_rounds), "a stale tail result should be demoted in place"
    assert any(f"call_{i}" not in still_called for i in dropped), "some rounds should be summarized away"

    for i in dropped:
        assert _fact(i) in _text(prompt), f"fact from dropped round {i} never reached the summarizer"
    # A retained row's call is outside the summarized turns, so its record names the call.
    assert "station_00.txt" in _turns_block(prompt)
    # Output of rows outside the window travels as assistant text, never as a user turn.
    assert not any(_fact(0) in m["content"] for m in prompt[1:-1] if m["role"] == "user")
    # The summarizer is told these results are leaving and that notes in them are data to record.
    assert SUMMARY_TOOL_OUTPUT_NOTE in _text(prompt)


def test_a_fact_past_the_old_per_message_cut_is_shown_when_the_result_fits():
    """12K-char results with the fact at 6K: the 4,000 + 1,500 character cut used to drop it."""
    rounds = 16
    compressed, prompt = _compress(_compressor(), _transcript(rounds))
    dropped = _stubbed_rounds(compressed, rounds)
    assert len(dropped) >= 8
    assert all(_fact(i) in _text(prompt) for i in dropped)
    assert "chars elided" not in _turns_block(prompt)
    assert _COMPRESSION_MARKER_PREFIX not in _turns_block(prompt)


def test_summarizer_input_stays_within_the_window_derived_bound():
    # 40 results of 30K chars is 1.2M chars of tool output; a 200K-token summarizer gets 200K chars. The
    # summarizer reads the window's own results cut to 6,000 chars each (about 150K here), so the budget has
    # to exceed that for any dropped output to be shown, and what is shown has to share the rest.
    compressor = _compressor(summary_window=200_000, main_window=1_000_000)
    budget = compressor.summary_input_budget_chars()
    assert budget == 200_000
    rounds = 40
    compressed, prompt = _compress(compressor, _transcript(rounds, chars=30_000))
    block = _turns_block(prompt)
    assert len(block) <= budget
    # Bounded by sharing the room, not by dropping whole results: every dropped round is still represented.
    dropped = _stubbed_rounds(compressed, rounds)
    assert len(dropped) > 30
    assert all(f"ticket T-{i:05d}" in block for i in dropped)
    assert _COMPRESSION_MARKER_PREFIX in block


@pytest.mark.parametrize("summary_window, main_window, expected", [
    (64_000, 200_000, 64_000),         # small summarizer: its own window binds
    (1_000_000, 200_000, 200_000),     # the transcript came from the main window; so does a fallback
    (2_000_000, 2_000_000, None),      # a huge window stops at the absolute ceiling
])
def test_bound_follows_the_summary_models_window(summary_window, main_window, expected):
    compressor = _compressor(summary_window=summary_window, main_window=main_window)
    assert compressor.summary_input_budget_chars() == (expected or SUMMARY_TOOL_OUTPUT_MAX_CHARS)


def test_compressed_messages_are_unchanged_apart_from_the_summary():
    """Only the summarizer's input grows: head, tail and their stubs are byte-identical."""
    with_output, _ = _compress(_compressor(), _transcript(30, chars=5_000))
    without, _ = _compress(_compressor(ratio=0), _transcript(30, chars=5_000))
    assert _without_archive_names(with_output) == _without_archive_names(without)


@pytest.mark.parametrize("overrides", [{"ratio": 0}, {"summary_window": None}])
def test_off_switch_and_unknown_window_keep_the_default_prompt(overrides):
    _compressed, prompt = _compress(_compressor(**overrides), _transcript())
    assert not any(_fact(i) in _text(prompt) for i in range(16))
    # Window results reach the summarizer as the serializer cuts them; no record names a retained row's call.
    assert _COMPRESSION_MARKER_PREFIX in _turns_block(prompt)
    assert "the call stays in the conversation" not in _text(prompt)
    assert SUMMARY_TOOL_OUTPUT_NOTE not in _text(prompt)


def test_feasibility_probe_installs_the_summary_models_window():
    """The bound is derived from the window the session-start probe resolves for the aux model."""
    from run_agent import AIAgent

    agent = AIAgent.__new__(AIAgent)
    agent.model, agent.provider, agent.base_url = "test-main-model", "openrouter", "https://openrouter.ai/api/v1"
    agent.compression_enabled = True
    agent._aux_compression_context_length_config = None
    agent._custom_providers = []
    compressor = agent.context_compressor = _compressor(summary_window=None, main_window=1_000_000)
    assert compressor.summary_input_budget_chars() == 0
    client = MagicMock(base_url="http://localhost/v1", api_key="test-key")
    with patch("agent.auxiliary_client._resolve_task_provider_model", return_value=("auto", None, None, None, None)), \
         patch("agent.auxiliary_client.get_text_auxiliary_client", return_value=(client, "aux")), \
         patch("agent.model_metadata.get_model_context_length", return_value=400_000), \
         patch.object(AIAgent, "_emit_status", lambda self, message: None, create=True):
        agent._check_compression_model_feasibility()
    assert compressor._summary_context_length == 400_000
    assert compressor.summary_input_budget_chars() == 400_000


def test_a_tight_budget_never_shows_less_of_a_result_than_before():
    """Window results the serializer already shows (cut to 6,000 chars) keep that rendering when an
    even share of the budget would be smaller; the stubbed results split what is left."""
    from agent.context_compressor_tool_output import DroppedToolOutput, dropped_tool_output_scope

    compressor = _compressor(summary_window=50_000, main_window=200_000)
    full = [{"role": "user", "content": "audit the logs"}]
    for i in range(12):
        full.append({"role": "assistant", "content": f"reading file {i}"})
        full.append({"role": "tool", "tool_call_id": f"call_{i}", "content": _result(i, 20_000)})
    # The prune stubs the ten oldest results and leaves the two newest whole.
    turns = [
        {**m, "content": f"[read_file] file {n} (20,000 chars)"} if m["role"] == "tool" and n < 21 else m
        for n, m in enumerate(full)
    ]
    dropped = DroppedToolOutput()
    dropped.note_rewrite(full, turns)
    # The two newest results, whole in the transcript, which the serializer shows cut to 6,000 chars.
    shown_today = [r for r in compressor._serialize_records_for_summary(turns) if r.startswith("[TOOL RESULT")][-2:]
    assert all(len(record) < 6_000 for record in shown_today)

    with dropped_tool_output_scope(dropped), \
         patch("agent.context_compressor.call_llm", return_value=_response()) as call:
        compressor._generate_summary(turns)
    block = _turns_block(call.call_args.kwargs["messages"])
    assert len(block) <= compressor.summary_input_budget_chars() == 50_000
    assert all(record.rstrip() in block for record in shown_today)
    assert all(f"ticket T-{i:05d}" in block for i in range(10))
