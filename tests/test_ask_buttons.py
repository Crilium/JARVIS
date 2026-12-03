"""Permission questions show Yes/No buttons in the app window; a click answers
straight away, and a spoken answer still works."""

import threading
import time

import pytest

import main


@pytest.fixture
def window(monkeypatch):
    """An app window watching, with JARVIS's speech switched off."""
    shown = []
    monkeypatch.setattr(main, "say", lambda text: None)
    monkeypatch.setattr(main, "CHANNEL", None)
    monkeypatch.setattr(main.face, "_listeners", [lambda event, data: shown.append((event, data))])
    while not main.typed.empty():
        main.typed.get_nowait()
    return shown


def wait_for_click(timeout, show=False):
    """A pretend listen(): hears nothing, until a button stops it."""
    end = time.time() + 5
    while not main.voice.STOP_LISTENING.is_set() and time.time() < end:
        time.sleep(0.01)
    return ""


@pytest.mark.parametrize("yes", [True, False])
def test_a_click_answers(window, monkeypatch, yes):
    monkeypatch.setattr(main.voice, "listen", wait_for_click)
    threading.Timer(0.1, main.answer_by_button, [yes]).start()
    started = time.time()
    assert main.confirm("Shall I delete x.txt, sir?") is yes
    assert time.time() - started < 2                  # didn't wait for the timeout
    assert ("ask", "Shall I delete x.txt, sir?") in window or any(
        e == "ask" and d and "delete x.txt" in d for e, d in window)
    assert window[-1] == ("ask", None)                 # the buttons are hidden again


def test_a_spoken_answer_still_works(window, monkeypatch):
    monkeypatch.setattr(main.voice, "listen", lambda timeout, show=False: "yes please")
    assert main.confirm("Shall I send it?")
    assert window[-1] == ("ask", None)
