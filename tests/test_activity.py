"""The live activity box: plain-English steps, and whether each one worked."""

import pytest

from jarvis import activity, agent, face
from test_agent_leftovers import event, make_brain


@pytest.mark.parametrize("name, args, words", [
    ("mcp__jarvis__open_app", {"name": "Spotify"}, "Opening Spotify"),
    ("WebSearch", {"query": "flights to Denver"}, "Searching the web: flights to Denver"),
    ("PowerShell", {"command": "dir", "description": "List downloads"},
     "Running a command: List downloads"),
    ("Read", {"file_path": r"C:\a\notes.txt"}, "Reading notes.txt"),
    ("advisor", {}, "Asking Opus for advice"),
    ("some_new_tool", {}, "Some new tool"),
])
def test_label(name, args, words):
    assert activity.label(name, args) == words


def test_label_hides_secrets_and_stays_short():
    words = activity.label("PowerShell", {"command": "x password=hunter2222 " + "y" * 300})
    assert "hunter2222" not in words and len(words) <= 100


@pytest.mark.parametrize("is_error, text, expected", [
    (False, "Opened Spotify.", "ok"),
    (False, "I couldn't find an app called 'x' in the Start menu.", "failed"),
    (True, "command not found", "failed"),
    (False, "Error: Spotify doesn't seem to be installed.", "failed"),
    (False, "Cancelled by the user at the confirmation prompt.", "skipped"),
    (True, "The user said no, so it was not done.", "skipped"),
])
def test_outcome(is_error, text, expected):
    assert activity.outcome(text, is_error) == expected


def test_request_reports_each_step_and_a_summary():
    seen = []
    listener = lambda kind, data: seen.append((kind, data))
    face.connect(listener)
    try:
        job = activity.Activity()
        job.call("1", "mcp__jarvis__open_app", {"name": "Spotify"})
        job.call("1", "mcp__jarvis__open_app", {"name": "Spotify"})     # repeats ignored
        job.call("2", "mcp__jarvis__approve", {})                       # internal: hidden
        job.result("1", False, "Opened Spotify.")
        job.call("3", "WebSearch", {"query": "x"})
        job.result("3", True, "no network")
        job.end()
    finally:
        face.disconnect(listener)
    assert [d["id"] for k, d in seen if k == "step"] == ["1", "3"]
    assert [d["outcome"] for k, d in seen if k == "step_done"] == ["ok", "failed"]
    assert seen[-1] == ("request", {"phase": "end", "summary": "1 of 2 steps failed"})


def test_claude_stream_becomes_calls_and_results(monkeypatch):
    monkeypatch.setattr(agent, "REQUEST_TIME_LIMIT", 2)    # fail fast, don't hang
    brain = make_brain()
    brain.proc.scripts.append([
        event(brain, "assistant", message={"content": [
            {"type": "tool_use", "id": "a", "name": "Read", "input": {"file_path": "f"}}]}),
        event(brain, "user", message={"content": [
            {"type": "tool_result", "tool_use_id": "a", "is_error": True,
             "content": [{"type": "text", "text": "no such file"}]}]}),
        event(brain, "result")])
    assert list(brain.ask("read f")) == [
        ("call", "a", "Read", {"file_path": "f"}), ("result", "a", True, "no such file")]


def test_a_question_shows_waiting_for_your_ok(monkeypatch):
    import main
    monkeypatch.setattr(main, "_JOB", object())
    monkeypatch.setattr(main, "ask_aloud", lambda *a, **k: "yes")
    phases = []
    listener = lambda kind, data: kind == "request" and phases.append(data["phase"])
    face.connect(listener)
    try:
        assert main.confirm("Delete it?")
    finally:
        face.disconnect(listener)
    assert phases == ["waiting", "resumed"]
