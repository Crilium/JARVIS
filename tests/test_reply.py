"""The reply printer: hiding the silent [not for me] / [go on] signals."""

import pytest

import main


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    monkeypatch.setattr(main, "SPEAK_REPLIES", False)


def feed(pieces):
    reply = main.Reply()
    for piece in pieces:
        reply.add(piece)
    return reply.close(), reply


@pytest.mark.parametrize("pieces, signal", [
    (["[not for me]"], "ignored"),
    (["[not", " for", " me]"], "ignored"),
    (["[neutral] [not for me]"], "ignored"),
    (["[go on]"], "go on"),
    (["[go", " on]"], "go on"),
    (["[warm] Good evening, sir."], None),
    (["[curious] Not", " for me to say, but..."], None),
])
def test_signals(pieces, signal):
    assert feed(pieces)[0] == signal


def test_normal_reply_is_shown(capsys):
    signal, reply = feed(["[happy] Twelve", ", sir."])
    out = capsys.readouterr().out
    assert signal is None and "Twelve, sir." in out and "[happy]" not in out


def test_signal_is_never_shown(capsys):
    feed(["[not for me]"])
    assert "not for me]" not in capsys.readouterr().out.replace("(That didn't", "")
