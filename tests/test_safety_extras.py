"""Secrets hidden from logs and memory, and the guard against repeated tool calls."""

import logging

from jarvis import loop_guard, redact


def test_secrets_are_hidden():
    text = ("my key is sk-ant-api03-abcdefghijklmnopqrstuvwxyz0123 and "
            "ghp_abcdefghijklmnopqrstuvwxyz0123456789 password: hunter22 ok")
    clean = redact.strip(text)
    assert "sk-ant" not in clean and "ghp_" not in clean and "hunter22" not in clean
    assert "[hidden api key]" in clean and "password: [hidden]" in clean
    assert clean.endswith("ok")


def test_ordinary_text_is_untouched():
    text = "Remind me at 10:30 to call Sam about the 2018 Honda Civic."
    assert redact.strip(text) == text and not redact.has_secret(text)


def test_log_lines_and_tracebacks_hide_secrets():
    formatter = redact.LogFormatter("%(message)s")
    try:
        raise ValueError("bad token Bearer abcdefghijklmnopqrstuvwxyz123456")
    except ValueError:
        import sys
        record = logging.LogRecord("jarvis", logging.ERROR, __file__, 1,
                                   "key %s", ("sk-ant-abcdefghijklmnopqrstuvwxyz",),
                                   sys.exc_info())
    written = formatter.format(record)
    assert "abcdefghijklmnopqrstuvwxyz" not in written
    assert "[hidden api key]" in written and "[hidden token]" in written


def test_memory_never_keeps_a_secret(fresh_memory):
    result = fresh_memory.remember("The user's GitHub token is "
                                   "ghp_abcdefghijklmnopqrstuvwxyz0123456789", "other", 3, [])
    assert "hidden" in result
    assert "ghp_" not in fresh_memory.recall("github token")


def test_loop_guard_stops_identical_calls_only():
    guard = loop_guard.LoopGuard(limit=3)
    for _ in range(3):
        assert guard.check("look_at_screen", {"question": "is it done?"}) is None
    assert guard.check("look_at_screen", {"question": "is it done?"}).startswith("Error")
    assert guard.check("look_at_screen", {"question": "what now?"}) is None   # new input
    assert guard.check("media", {"action": "next"}) is None
