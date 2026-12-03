"""Built-in commands ("learn my voice"...) are passed on to the brain afterwards,
so "can you do that again?" makes sense to him."""

import main


def test_learn_my_voice_is_passed_on_with_the_next_request(monkeypatch):
    monkeypatch.setattr(main, "say", lambda text: None)
    monkeypatch.setattr(main.voice, "learn_voice", lambda: "I've learned your voice from 4 sentences.")
    monkeypatch.setattr(main.voice, "has_voiceprint", lambda: False)
    main._BUILT_IN_DONE.clear()
    main.handle("learn my voice")

    note = main.handled_without_brain()
    assert "learn my voice" in note and "learned your voice" in note
    assert main.handled_without_brain() == ""     # only passed on once
