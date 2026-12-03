"""JARVIS restarting himself: by voice, or when the brain decides to."""

import subprocess
import sys

import pytest

import main
from jarvis import instance


@pytest.fixture(autouse=True)
def not_really(monkeypatch):
    """Never leave a restart switched on (the test run would 'restart' on exit)."""
    monkeypatch.setattr(main, "RESTARTING", False)
    monkeypatch.setattr(main, "POWERING_DOWN", False)
    monkeypatch.setattr(main, "say", lambda text: None)
    monkeypatch.setattr(main, "BACKGROUND", set())


def test_restart_yourself_by_voice():
    assert main.handle("restart yourself") == "exit"
    assert main.RESTARTING


def test_the_brain_can_restart_him():
    assert "restart" in main.restart_jarvis()
    assert main.RESTARTING and main.POWERING_DOWN


def test_busy_asks_first(monkeypatch):
    monkeypatch.setattr(main, "BACKGROUND", {"downloading Gemma"})
    monkeypatch.setattr(main, "confirm", lambda question: False)
    assert main.restart() == "done" and not main.RESTARTING


def test_starts_the_same_way_again(monkeypatch):
    started = []
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, **kw: started.append((cmd, kw)))
    monkeypatch.setattr(sys, "argv", ["S:\\JARVIS\\app.py", "--browser", instance.RESTARTED])
    main.start_again()
    cmd, kw = started[0]
    assert cmd[0] == sys.executable and cmd[1].endswith("app.py")
    assert cmd[2:] == ["--browser", instance.RESTARTED]       # flag not doubled
    assert kw["cwd"] == main.START_FOLDER
