"""A fresh Claude session after a quiet spell, with a recap of the last exchanges."""

import main


class FakeBrain:
    def __init__(self):
        self.restarts, self.asked = 0, []

    def running(self):
        return True

    def restart(self):
        self.restarts += 1


def test_fresh_session_only_after_a_quiet_spell(monkeypatch):
    brain = FakeBrain()
    monkeypatch.setattr(main, "brain", brain)
    monkeypatch.setattr(main, "FRESH_SESSION_MINUTES", 20)
    monkeypatch.setattr(main, "BUSY_WITH", None)
    monkeypatch.setattr(main, "_recap", "")
    monkeypatch.setattr(main, "conversation", [
        {"role": "system", "content": "..."},
        {"role": "user", "content": "Remind me what the dentist said"},
        {"role": "assistant", "content": "Tuesday at 3, sir."}])
    monkeypatch.setattr(main, "_last_asked", 1000.0)
    assert not main.refresh_idle_brain(now=1000 + 19 * 60)        # not quiet long enough
    monkeypatch.setattr(main, "BUSY_WITH", "working on a request")
    assert not main.refresh_idle_brain(now=1000 + 30 * 60)        # busy
    monkeypatch.setattr(main, "BUSY_WITH", None)
    assert main.refresh_idle_brain(now=1000 + 30 * 60) and brain.restarts == 1
    assert "Tuesday at 3" in main._recap and "dentist" in main._recap
    assert not main.refresh_idle_brain(now=1000 + 90 * 60)        # nothing asked since
    monkeypatch.setattr(main, "_last_asked", 1000.0)
    monkeypatch.setattr(main, "FRESH_SESSION_MINUTES", 0)         # setting: never
    assert not main.refresh_idle_brain(now=1000 + 90 * 60) and brain.restarts == 1


def test_recap_goes_with_the_next_message_once(monkeypatch):
    sent = []
    monkeypatch.setattr(main, "_ask_claude", lambda text, note, full: sent.append(note))
    monkeypatch.setattr(main, "_recap", "(Earlier: the dentist)\n")
    main.ask_claude("And what time was it?")
    main.ask_claude("Thanks.")
    assert sent == ["(Earlier: the dentist)\n", ""] and main._last_asked is not None


def test_recap_is_short():
    chat = [{"role": "system", "content": ""}] + [
        {"role": r, "content": "word " * 400} for r in ("user", "assistant") * 5]
    assert len(main.recap_of(chat)) < 1400 and main.recap_of(chat[:1]) == ""
