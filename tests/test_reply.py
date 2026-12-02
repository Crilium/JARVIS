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


# --- Cutting in while JARVIS talks: "wait" pauses him, "stop" stops him ---

def cut_in(monkeypatch, phrase, heard=("The first point is speed.",)):
    """A reply the user cut into with `phrase` after hearing `heard`."""
    reply = main.Reply()
    reply.add("[calm] The first point is speed. The second is cost.")
    reply.heard = list(heard)
    main.voice.INTERRUPT_PHRASE = phrase
    main.voice.INTERRUPTED.set()
    try:
        return reply.close()
    finally:
        main.voice.INTERRUPTED.clear()


@pytest.mark.parametrize("phrase", ["wait", "hold on", "jarvis", "pause"])
def test_pausing_him_remembers_where_he_was(monkeypatch, phrase):
    assert cut_in(monkeypatch, phrase) == "paused"
    assert main.CUT_OFF["heard"] == ["The first point is speed."]
    assert "The second is cost." in main.CUT_OFF["written"]


@pytest.mark.parametrize("phrase", ["stop", "shut up", "that's enough", "cancel"])
def test_stop_and_then_silence_stays_stopped(monkeypatch, phrase):
    asked = []
    assert cut_in(monkeypatch, phrase) == "interrupted"
    monkeypatch.setattr(main, "next_answer", lambda **kwargs: "")
    monkeypatch.setattr(main, "ask_jarvis", lambda *a, **kw: asked.append(a))
    assert main.hear_the_rest("interrupted") == "done" and not asked
    assert main.CUT_OFF is None


def test_stop_and_then_a_question_still_carries_on(monkeypatch):
    """"Stop" is often "wait" misheard, and "stop - what's that?" wants the rest."""
    handled = []
    cut_in(monkeypatch, "stop")
    monkeypatch.setattr(main, "next_answer", lambda **kwargs: "what's a heat sink?")
    monkeypatch.setattr(main, "handle", lambda text, **kw: handled.append((text, kw)) or "done")
    assert main.hear_the_rest("interrupted") == "done"
    assert "carry on with your earlier reply" in handled[0][1]["note"]
    assert handled[0][1]["full_model"]     # the quick model forgets to go back


def test_resuming_can_be_switched_off(monkeypatch):
    monkeypatch.setattr(main, "RESUME_AFTER_INTERRUPT", False)
    main.CUT_OFF = None
    assert cut_in(monkeypatch, "wait") == "interrupted"
    assert main.hear_the_rest("interrupted") == "interrupted"


def test_silence_after_a_pause_means_carry_on(monkeypatch):
    asked = []
    cut_in(monkeypatch, "wait")
    monkeypatch.setattr(main, "next_answer", lambda **kwargs: "")
    monkeypatch.setattr(main, "ask_jarvis", lambda text, **kw: asked.append((text, kw)))
    assert main.hear_the_rest("paused") == "done"
    text, kw = asked[0]
    assert "carry on" in text and "The first point is speed." in kw["note"]
    assert "The second is cost." in kw["note"] and main.CUT_OFF is None


def test_words_after_a_pause_are_answered_with_the_context(monkeypatch):
    handled = []
    cut_in(monkeypatch, "jarvis")
    monkeypatch.setattr(main, "next_answer", lambda **kwargs: "what about quality?")
    monkeypatch.setattr(main, "handle", lambda text, **kw: handled.append((text, kw)) or "done")
    assert main.hear_the_rest("paused") == "done"
    text, kw = handled[0]
    assert text == "what about quality?" and "carry on with your earlier reply" in kw["note"]


@pytest.mark.parametrize("words", ["Never mind.", "forget it", "Stop", "no thanks"])
def test_he_drops_it_when_told_to(monkeypatch, words):
    asked = []
    cut_in(monkeypatch, "wait")
    monkeypatch.setattr(main, "next_answer", lambda **kwargs: words)
    monkeypatch.setattr(main, "ask_jarvis", lambda *a, **kw: asked.append(a))
    monkeypatch.setattr(main, "handle", lambda *a, **kw: asked.append(a))
    assert main.hear_the_rest("paused") == "done" and not asked


def test_the_continuation_keeps_what_the_answer_had_read(monkeypatch):
    """A paused answer that read outside content stays careful when it carries on."""
    seen = []
    cut_in(monkeypatch, "wait")
    exposure = main.Exposure()
    exposure.untrusted = True
    main.CUT_OFF["exposure"] = exposure
    monkeypatch.setattr(main, "next_answer", lambda **kwargs: "")
    monkeypatch.setattr(main, "ask_jarvis",
                        lambda *a, **kw: seen.append(main.Exposure.for_request()))
    main.hear_the_rest("paused")
    assert seen[0] is exposure and main.Exposure.for_request() is not exposure
