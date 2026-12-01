"""Shutting down safely: timers survive restarts, busy work is checked first,
and the shutdown steps run once, in order."""

import logging
import time

import pytest

import main
from jarvis import tools


@pytest.fixture
def timer_file(tmp_path, monkeypatch):
    monkeypatch.setattr(tools, "TIMERS_FILE", tmp_path / "timers.json")
    rang = []
    monkeypatch.setattr(tools, "NOTIFY", rang.append)
    return rang


def test_timers_are_saved_and_resume(timer_file):
    tools._save_timers([
        {"id": "1", "label": "tea timer", "ends_at": time.time() - 5},     # finished while off
        {"id": "2", "label": "pasta timer", "ends_at": time.time() + 600},
    ])
    assert tools.resume_timers() == ["tea timer"]
    assert [label for label, _ in tools.running_timers()] == ["pasta timer"]
    assert [t["id"] for t in tools._load_timers()] == ["2"]


def test_a_timer_rings_and_is_forgotten(timer_file):
    tools.set_timer(0.002, "egg timer")          # about a tenth of a second
    assert tools.running_timers()
    deadline = time.time() + 3
    while not timer_file and time.time() < deadline:
        time.sleep(0.05)
    assert timer_file and "egg timer" in timer_file[0]
    assert tools._load_timers() == []


@pytest.fixture
def quiet(monkeypatch, timer_file):
    monkeypatch.setattr(main, "SPEAK_REPLIES", False)
    said = []
    monkeypatch.setattr(main, "say", said.append)
    monkeypatch.setattr(main, "BACKGROUND", set())
    while not main.typed.empty():
        main.typed.get_nowait()
    return said


def test_power_down_mentions_running_timers(quiet):
    tools._save_timers([{"id": "1", "label": "pizza timer", "ends_at": time.time() + 600}])
    assert main.power_down() == "exit"
    assert "pizza timer will carry on" in quiet[-1]


def test_power_down_asks_during_a_download(quiet):
    main.BACKGROUND.add("downloading Gemma")
    main.typed.put("no")
    assert main.power_down() == "done"
    main.typed.put("yes")
    assert main.power_down() == "exit"


def test_busy_reasons():
    main.BUSY_WITH = "working on a request"
    try:
        assert main.busy_reasons()[0] == "working on a request"
    finally:
        main.BUSY_WITH = None


def test_shutdown_runs_each_step_once_in_order(monkeypatch):
    ran = []
    monkeypatch.setattr(main.desktop, "end_request", lambda: ran.append("mouse"))
    monkeypatch.setattr(main.brain, "stop", lambda: ran.append("claude"))
    monkeypatch.setattr(main.voice, "shutdown", lambda: (_ for _ in ()).throw(RuntimeError))
    monkeypatch.setattr(main.gemma, "unload", lambda: ran.append("gemma"))
    monkeypatch.setattr(logging, "shutdown", lambda: ran.append("log"))
    monkeypatch.setattr(main.threading, "Timer", _NoTimer)
    monkeypatch.setattr(main, "_shut_down", False)
    main.shutdown()
    main.shutdown()                       # a second call does nothing
    assert ran == ["mouse", "claude", "gemma", "log"]   # a failing step doesn't stop the rest


class _NoTimer:
    """Stands in for the watchdog so the test run isn't killed."""
    def __init__(self, *args, **kwargs):
        self.daemon = True

    def start(self):
        pass
