"""A fresh Claude session after a quiet spell, with a recap of the last exchanges."""

import main


class FakeBrain:
    def __init__(self):
        self.restarts, self.asked = 0, []
        self.context_tokens, self.model = 0, None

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


def test_fresh_session_once_the_conversation_is_long(monkeypatch):
    brain = FakeBrain()
    monkeypatch.setattr(main, "brain", brain)
    monkeypatch.setattr(main, "FRESH_SESSION_TOKENS", 60000)
    monkeypatch.setattr(main, "BUSY_WITH", None)
    monkeypatch.setattr(main, "_recap", "")
    monkeypatch.setattr(main, "_last_asked", 1000.0)
    brain.context_tokens = 40000
    assert not main.refresh_idle_brain(now=1000 + 60)             # still small
    brain.context_tokens = 70000
    monkeypatch.setattr(main, "FRESH_SESSION_TOKENS", 0)          # setting: never
    assert not main.refresh_idle_brain(now=1000 + 60)
    monkeypatch.setattr(main, "FRESH_SESSION_TOKENS", 60000)
    assert main.refresh_idle_brain(now=1000 + 60) and brain.restarts == 1


def test_no_quick_model_while_the_full_one_remembers_the_chat(monkeypatch):
    brain = FakeBrain()
    monkeypatch.setattr(main, "brain", brain)
    monkeypatch.setattr(main, "_last_asked", 1000.0)
    brain.context_tokens = 30000
    assert main._full_model_is_warm(now=1000 + 60)
    assert not main._full_model_is_warm(now=1000 + 10 * 60)       # its cache has expired
    brain.model = "haiku"
    assert not main._full_model_is_warm(now=1000 + 60)            # already on the quick one
    brain.model, brain.context_tokens = None, 3000
    assert not main._full_model_is_warm(now=1000 + 60)            # small: switching is cheap


def test_recap_goes_with_the_next_message_once(monkeypatch):
    sent = []
    monkeypatch.setattr(main, "_ask_claude", lambda text, note, full: sent.append(note))
    monkeypatch.setattr(main, "_recap", "(Earlier: the dentist)\n")
    main.ask_claude("And what time was it?")
    main.ask_claude("Thanks.")
    assert sent == ["(Earlier: the dentist)\n", ""] and main._last_asked is not None


def test_recap_is_short():
    chat = [{"role": "system", "content": ""}] + [
        {"role": r, "content": "word " * 400} for r in ("user", "assistant") * 20]
    assert len(main.recap_of(chat)) < 3600 and main.recap_of(chat[:1]) == ""


def test_recap_covers_about_ten_questions():
    chat = [{"role": "system", "content": ""}] + [
        {"role": r, "content": f"{r} {n}"} for n in range(15) for r in ("user", "assistant")]
    recap = main.recap_of(chat)
    assert "user 5" in recap and "assistant 14" in recap and "user 4" not in recap


def chat_about_the_dentist(monkeypatch):
    monkeypatch.setattr(main, "conversation", [
        {"role": "system", "content": "..."},
        {"role": "user", "content": "The dentist is Tuesday at 3, password hunter2x"},
        {"role": "assistant", "content": "Noted, sir."}])
    monkeypatch.setattr(main, "_recap", "")


def test_recap_survives_a_restart(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "RECAP_FILE", str(tmp_path / "recap.json"))
    monkeypatch.setattr(main.cloud, "PRIVATE_MODE", False)
    chat_about_the_dentist(monkeypatch)
    main.save_recap()
    main.conversation[1:] = []                       # restarted: nothing in mind
    main.load_recap()
    assert "Tuesday at 3" in main._recap


def test_no_recap_kept_in_private_mode_or_when_old(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "RECAP_FILE", str(tmp_path / "recap.json"))
    chat_about_the_dentist(monkeypatch)
    monkeypatch.setattr(main.cloud, "PRIVATE_MODE", True)
    main.save_recap()
    main.load_recap()
    assert main._recap == ""
    monkeypatch.setattr(main.cloud, "PRIVATE_MODE", False)
    main.save_recap()
    monkeypatch.setattr(main.time, "time", lambda: 10 ** 11)   # far in the future
    main.load_recap()
    assert main._recap == ""


def test_tokens_are_counted_from_claude_codes_stream(monkeypatch):
    import json

    from jarvis import agent
    monkeypatch.setattr(agent, "REQUEST_TIME_LIMIT", 2)    # fail fast, never hang
    monkeypatch.setattr(agent.AgentBrain, "restart", lambda self: None)

    class Proc:
        """Stands in for Claude Code: when it is sent the request, it answers with
        two steps of one request (events from before the request would be thrown
        away as leftovers, so they must arrive after it)."""
        def __init__(self, brain):
            self.brain, self.stdin = brain, self

        def write(self, line):
            if json.loads(line)["type"] != "user":
                return
            for usage in ({"input_tokens": 5, "cache_creation_input_tokens": 1000,
                           "cache_read_input_tokens": 20000},
                          {"input_tokens": 3, "cache_creation_input_tokens": 200,
                           "cache_read_input_tokens": 21000}):
                self.brain.events.put(("event", {"type": "stream_event", "event": {
                    "type": "message_start", "message": {"model": "m", "usage": usage}}},
                    self))
                self.brain.events.put(("event", {"type": "stream_event", "event": {
                    "type": "message_delta", "delta": {}, "usage": {"output_tokens": 40}}},
                    self))
            self.brain.events.put(("event", {"type": "result"}, self))

        def flush(self):
            pass

        def poll(self):
            return None

    brain = agent.AgentBrain("prompt")
    brain.proc = Proc(brain)
    list(brain.ask("hi"))
    assert brain.usage == {"calls": 2, "fresh": 8, "cache_write": 1200,
                           "cache_read": 41000, "output": 80}
    assert brain.context_tokens == 21203                   # what the last step read
