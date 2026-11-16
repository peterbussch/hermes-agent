"""The summarizer is told where the session runs, and not to report where it runs itself.

The summary template asks for the working directory under "Active State", but the summary prompt named
none. A summarizer that is itself an agent runtime (the Claude subscription provider drives a native CLI
from a private temp directory) is shown an environment block for its own process and wrote that
directory into every summary. The prompt now carries the directory the session's system prompt states
and rules the summarizer's own environment out.
"""

from unittest.mock import MagicMock, patch

from agent.context_compressor import ContextCompressor
from agent.prompt_builder import build_environment_hints
from agent.runtime_cwd import reset_session_cwd, set_session_cwd

_RULE_OUT = "describe the summarizer, not this session"


def _summary_prompt():
    with patch("agent.context_compressor.get_model_context_length", return_value=100_000):
        compressor = ContextCompressor(model="test/model", quiet_mode=True)
    response = MagicMock()
    response.choices = [MagicMock()]
    response.choices[0].message.content = "## Goal\nsummary"
    turns = [{"role": "user", "content": "build the report"}, {"role": "assistant", "content": "built it"}]
    with patch("agent.context_compressor.call_llm", return_value=response) as call:
        assert compressor._generate_summary(turns) is not None
    return call.call_args.kwargs["messages"][0]["content"]


def test_summary_prompt_names_the_directory_the_system_prompt_states(tmp_path, monkeypatch):
    monkeypatch.delenv("TERMINAL_ENV", raising=False)
    token = set_session_cwd(str(tmp_path))
    try:
        prompt = _summary_prompt()
        # Same source as the main model's environment block, so the two cannot disagree.
        assert f"Current working directory: {tmp_path}" in build_environment_hints()
    finally:
        reset_session_cwd(token)
    assert f"The session's working directory is {tmp_path}." in prompt
    assert _RULE_OUT in prompt


def test_remote_backend_gets_the_rule_without_a_host_directory(tmp_path, monkeypatch):
    """Tools run in the container: the host cwd is not the session's, so none is named."""
    monkeypatch.setenv("TERMINAL_ENV", "docker")
    token = set_session_cwd(str(tmp_path))
    try:
        prompt = _summary_prompt()
    finally:
        reset_session_cwd(token)
    assert str(tmp_path) not in prompt
    assert _RULE_OUT in prompt


def test_a_failed_directory_lookup_does_not_block_the_summary():
    with patch("agent.prompt_builder.session_working_directory", side_effect=RuntimeError("unscoped")):
        prompt = _summary_prompt()
    assert "The session's working directory is" not in prompt
    assert _RULE_OUT in prompt
