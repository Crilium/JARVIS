"""Closing JARVIS by voice, and asking when "shut down" is ambiguous."""

import pytest

import main


@pytest.fixture
def quiet(monkeypatch):
    monkeypatch.setattr(main, "SPEAK_REPLIES", False)
    asked = []
    monkeypatch.setattr(main, "ask_jarvis",
                        lambda text, *a, **k: asked.append(text) or None)
    while not main.typed.empty():
        main.typed.get_nowait()
    return asked


@pytest.mark.parametrize("said", ["power down", "Go to sleep.", "goodbye", "exit",
                                  "Jarvis, power down", "turn yourself off"])
def test_clear_phrases_close_jarvis(quiet, said):
    assert main.handle(said) == "exit"


@pytest.mark.parametrize("answer, outcome, sent_to_brain", [
    ("you", "exit", None),
    ("the computer please", "done", "Shut down the computer."),
    ("never mind", "done", None),
])
def test_ambiguous_shutdown_asks_which(quiet, answer, outcome, sent_to_brain):
    main.typed.put(answer)
    assert main.handle("shut down") == outcome
    assert quiet == ([sent_to_brain] if sent_to_brain else [])


def test_not_addressed_never_closes(quiet):
    assert main.handle("power down", uncertain=True) != "exit"
