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


def test_an_empty_reply_is_never_silent(capsys):
    """If the brain finishes without a word, JARVIS still says something."""
    reply = main.Reply()
    assert reply.close() is None
    assert "say that again" in capsys.readouterr().out and main.LAST_REPLY
    reply = main.Reply()
    reply.add("[calm] ")                 # only a mood tag: still nothing said
    reply.close(acted=True)
    assert "Done" in main.LAST_REPLY


def test_no_filler_line_after_a_signal_or_a_breakdown(capsys):
    feed(["[not for me]"])
    reply = main.Reply()
    reply.close(failed=True)             # the error is reported elsewhere
    assert "say that again" not in capsys.readouterr().out and not main.LAST_REPLY


def test_unfinished_sentence_is_answered_if_nothing_more_comes(monkeypatch):
    """[go on] used to end in silence when you'd actually finished."""
    asked = []
    monkeypatch.setattr(main.voice, "listen", lambda **kwargs: "")
    monkeypatch.setattr(main, "ask_jarvis", lambda text, **kwargs: asked.append(text) or "go on")
    assert main.hear_the_rest("go on", "remind me to") == "done"   # and never waits twice
    assert len(asked) == 1 and "remind me to" in asked[0]
