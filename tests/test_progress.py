"""Spoken progress updates during long jobs: when JARVIS speaks up, and when not."""

from jarvis import progress


def test_quiet_for_a_quick_request():
    p = progress.Progress(100.0, enabled=True)
    assert p.due(101.0) == ""                       # answered fast: nothing said


def test_says_it_heard_you_once_after_a_few_seconds():
    p = progress.Progress(100.0, enabled=True)
    line = p.due(100.0 + progress.FIRST_AFTER)
    assert line in progress.ACKNOWLEDGEMENTS
    assert p.due(100.0 + progress.FIRST_AFTER + 1) == ""   # not again straight away


def test_updates_come_every_so_often_and_name_the_activity():
    p = progress.Progress(0.0, enabled=True)
    p.due(progress.FIRST_AFTER)                     # "on it"
    p.step("WebSearch")
    t = progress.FIRST_AFTER
    assert p.due(t + progress.EVERY - 1) == ""
    line = p.due(t + progress.EVERY)
    assert "searching the web" in line or line in progress.UPDATES_PLAIN


def test_unknown_tool_gets_a_plain_update():
    p = progress.Progress(0.0, enabled=True)
    p.due(progress.FIRST_AFTER)
    p.step("mcp__jarvis__something_new")
    assert p.due(progress.FIRST_AFTER + progress.EVERY) in progress.UPDATES_PLAIN


def test_speaking_restarts_the_wait():
    p = progress.Progress(0.0, enabled=True)
    p.spoke(10.0)                                   # a real reply started: no "on it" needed
    assert p.due(10.0 + progress.FIRST_AFTER + 1) == ""
    assert p.due(10.0 + progress.EVERY) != ""


def test_switched_off_never_speaks():
    p = progress.Progress(0.0, enabled=False)
    assert p.due(1000.0) == ""


def test_tool_names_become_plain_words():
    assert progress.describe("mcp__google__gmail_read") == "going through your email"
    assert progress.describe("Bash") == "running a command"
    assert progress.describe("") == ""
