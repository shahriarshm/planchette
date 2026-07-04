import os

from planchette import agent_panel
from planchette.agent_panel import render_event
from planchette.windows import WindowHandle


def _handle():
    return WindowHandle(window_id=1, pid=2, x=0.0, y=0.0, width=800.0,
                        height=600.0, owner="Notes", title="Doc")


def test_init_event_is_silent():
    assert render_event({"type": "system", "subtype": "init",
                         "session_id": "s1"}) is None


def test_tool_result_user_event_is_silent():
    assert render_event({"type": "user", "message": {"content": []}}) is None


def test_assistant_text_stripped():
    ev = {"type": "assistant", "message": {"content": [
        {"type": "text", "text": "Clicking the field.\n"}]}}
    assert render_event(ev) == "Clicking the field."


def test_assistant_bash_tool_use():
    ev = {"type": "assistant", "message": {"content": [
        {"type": "tool_use", "name": "Bash",
         "input": {"command": "planchette click 512 88"}}]}}
    assert render_event(ev) == "→ planchette click 512 88"


def test_assistant_read_tool_use_shows_basename():
    ev = {"type": "assistant", "message": {"content": [
        {"type": "tool_use", "name": "Read",
         "input": {"file_path": "/Users/x/.planchette/shot.png"}}]}}
    assert render_event(ev) == "→ read shot.png"


def test_other_tool_use_shows_name():
    ev = {"type": "assistant", "message": {"content": [
        {"type": "tool_use", "name": "Grep", "input": {}}]}}
    assert render_event(ev) == "→ Grep"


def test_mixed_blocks_join_lines():
    ev = {"type": "assistant", "message": {"content": [
        {"type": "text", "text": "Looking."},
        {"type": "tool_use", "name": "Bash",
         "input": {"command": "planchette capture"}}]}}
    assert render_event(ev) == "Looking.\n→ planchette capture"


def test_assistant_with_no_renderable_blocks_is_silent():
    ev = {"type": "assistant", "message": {"content": [
        {"type": "text", "text": "   \n"}]}}
    assert render_event(ev) is None


def test_result_success():
    assert render_event({"type": "result", "subtype": "success",
                         "is_error": False, "result": "done it"}) == "— done"


def test_result_error_shows_text():
    out = render_event({"type": "result", "subtype": "error_during_execution",
                        "is_error": True, "result": "boom"})
    assert out == "✗ boom"


def test_long_command_truncated_to_one_line():
    ev = {"type": "assistant", "message": {"content": [
        {"type": "tool_use", "name": "Bash",
         "input": {"command": "planchette type " + "x y " * 80}}]}}
    out = render_event(ev)
    assert "\n" not in out
    assert len(out) <= 110
    assert out.endswith("…")


def test_build_env_appends_common_bin_dirs(monkeypatch):
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    parts = agent_panel.build_env()["PATH"].split(":")
    assert parts[:2] == ["/usr/bin", "/bin"]  # original PATH wins
    assert os.path.expanduser("~/.local/bin") in parts
    assert "/opt/homebrew/bin" in parts
    assert "/usr/local/bin" in parts


def test_build_env_no_duplicates(monkeypatch):
    monkeypatch.setenv("PATH", "/opt/homebrew/bin:/usr/bin")
    parts = agent_panel.build_env()["PATH"].split(":")
    assert parts.count("/opt/homebrew/bin") == 1


def test_find_bin_uses_built_env(monkeypatch, tmp_path):
    exe = tmp_path / "claude"
    exe.write_text("#!/bin/sh\n")
    exe.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    assert agent_panel.find_bin(agent_panel.AGENTS["claude"]) == str(exe)


def test_find_bin_missing(monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setattr(agent_panel, "EXTRA_BIN_DIRS", ())
    assert agent_panel.find_bin(agent_panel.AGENTS["claude"]) is None


def test_claude_parser_extracts_sid_and_text():
    parse = agent_panel.AGENTS["claude"].make_parser()
    sid, text = parse({"type": "system", "subtype": "init", "session_id": "sid-1"})
    assert (sid, text) == ("sid-1", None)
    sid, text = parse({"type": "result", "subtype": "success",
                       "session_id": "sid-1", "result": "ok"})
    assert (sid, text) == ("sid-1", "— done")


def test_claude_adapter_uses_module_build_argv():
    assert agent_panel.AGENTS["claude"].build_argv is agent_panel.build_argv


def test_every_agent_declares_models():
    for adapter in agent_panel.AGENTS.values():
        assert adapter.models  # model-picker source; first entry is the default


def test_build_prompt_mentions_window_loop_and_goal():
    p = agent_panel.build_prompt(_handle(), "reply ok")
    assert "Notes — Doc" in p
    assert "planchette capture" in p
    assert "do NOT run `planchette pick`" in p
    assert p.endswith("Goal: reply ok")


def test_build_argv_first_turn():
    argv = agent_panel.build_argv("/bin/claude", "PROMPT", "claude-sonnet-5")
    assert argv[:3] == ["/bin/claude", "-p", "PROMPT"]
    for flag in ("--output-format", "stream-json", "--verbose"):
        assert flag in argv
    assert argv[argv.index("--model") + 1] == "claude-sonnet-5"
    assert argv[-3:] == ["--allowedTools", "Bash(planchette:*)", "Read"]
    assert "--resume" not in argv


def test_build_argv_resume_keeps_allowed_tools_last():
    argv = agent_panel.build_argv("/bin/claude", "again", "claude-sonnet-5",
                                  resume="sid-1")
    i = argv.index("--resume")
    assert argv[i + 1] == "sid-1"
    # variadic --allowedTools must stay last or it swallows later flags
    assert argv.index("--allowedTools") > i


def test_gemini_argv_first_turn_and_resume():
    a = agent_panel.AGENTS["gemini"]
    assert a.build_argv("/bin/gemini", "PROMPT", "gemini-2.5-pro", None) == [
        "/bin/gemini", "-p", "PROMPT",
        "--output-format", "stream-json", "--approval-mode=yolo",
        "-m", "gemini-2.5-pro"]
    assert a.build_argv("/bin/gemini", "again", "gemini-2.5-pro",
                        "sid-9")[-2:] == ["-r", "sid-9"]


def test_gemini_env_extra_sets_trust():
    # Untrusted-folder downgrade aborts headless runs (smoke results, 2026-07-06).
    assert agent_panel.AGENTS["gemini"].env_extra == {
        "GEMINI_CLI_TRUST_WORKSPACE": "true"}


def test_gemini_parser_full_turn():
    parse = agent_panel.AGENTS["gemini"].make_parser()
    assert parse({"type": "init", "session_id": "g-1", "model": "m"}) == ("g-1", None)
    assert parse({"type": "message", "role": "user", "content": "goal"}) == (None, None)
    # assistant text arrives as delta chunks: buffered, not rendered yet
    assert parse({"type": "message", "role": "assistant",
                  "content": "Click", "delta": True}) == (None, None)
    assert parse({"type": "message", "role": "assistant",
                  "content": "ing.", "delta": True}) == (None, None)
    # a tool call flushes buffered text above the command one-liner
    sid, text = parse({"type": "tool_use", "tool_name": "run_shell_command",
                       "tool_id": "t1",
                       "parameters": {"command": "planchette click 3 4"}})
    assert (sid, text) == (None, "Clicking.\n→ planchette click 3 4")
    assert parse({"type": "tool_result", "tool_id": "t1",
                  "status": "success", "output": "ok"}) == (None, None)
    assert parse({"type": "result", "status": "success"}) == (None, "— done")


def test_gemini_parser_error_result():
    parse = agent_panel.AGENTS["gemini"].make_parser()
    sid, text = parse({"type": "result", "status": "error",
                       "error": {"type": "x", "message": "quota exceeded"}})
    assert text == "✗ quota exceeded"


def test_gemini_parser_non_shell_tool():
    parse = agent_panel.AGENTS["gemini"].make_parser()
    _, text = parse({"type": "tool_use", "tool_name": "read_file",
                     "tool_id": "t2", "parameters": {"path": "/tmp/shot.png"}})
    assert text == "→ read_file"


def test_gemini_setup_writes_capped_settings(monkeypatch, tmp_path):
    import json
    monkeypatch.setattr(agent_panel.session, "SESSION_DIR", tmp_path)
    agent_panel.AGENTS["gemini"].setup()
    data = json.loads((tmp_path / ".gemini" / "settings.json").read_text())
    assert data["tools"]["core"] == ["run_shell_command(planchette)", "read_file"]
    assert "run_shell_command(planchette)" in data["tools"]["allowed"]


def _fake_bins(tmp_path, *names):
    for name in names:
        exe = tmp_path / name
        exe.write_text("#!/bin/sh\n")
        exe.chmod(0o755)


def test_available_agents_orders_and_paths(monkeypatch, tmp_path):
    _fake_bins(tmp_path, "claude", "gemini")
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setattr(agent_panel, "EXTRA_BIN_DIRS", ())
    avail = agent_panel.available_agents()
    assert [(a.name, b) for a, b in avail] == [
        ("claude", str(tmp_path / "claude")),
        ("gemini", str(tmp_path / "gemini"))]


def test_available_agents_partial(monkeypatch, tmp_path):
    _fake_bins(tmp_path, "gemini")
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setattr(agent_panel, "EXTRA_BIN_DIRS", ())
    assert [a.name for a, _ in agent_panel.available_agents()] == ["gemini"]


def test_available_agents_none(monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setattr(agent_panel, "EXTRA_BIN_DIRS", ())
    assert agent_panel.available_agents() == []
