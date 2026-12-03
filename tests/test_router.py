"""Model routing: simple messages to the fast model, complex ones to the full model."""

import pytest

from jarvis import agent, router


@pytest.mark.parametrize("message", [
    "Hello JARVIS", "thanks", "open Spotify", "turn the volume down", "next song",
    "set a timer for 5 minutes", "what time is it", "who is the president of France",
    "how tall is the Eiffel Tower", "take a screenshot", "tell me a joke",
])
def test_simple(message):
    assert router.classify(message)[0] == "simple"


@pytest.mark.parametrize("message", [
    "write a python script that renames my photos", "why does my code throw a KeyError",
    "compare the RTX 4070 and 4080 for gaming", "research the best 3D printers",
    "reply to the email from Bob", "make a bracket in SolidCraft",
    "open Chrome and then search for flights to Denver", "explain how a jet engine works",
    "can you help me plan my week", "delete the old screenshots folder",
    " ".join(["word"] * 30),
])
def test_complex(message):
    assert router.classify(message)[0] == "complex"


def test_routing_off_uses_full_model(monkeypatch):
    monkeypatch.setattr(router, "ROUTING", False)
    assert router.choose("hello")[0] == router.FULL_MODEL


def test_failed_check_uses_full_model(monkeypatch):
    monkeypatch.setattr(router, "ROUTING", True)
    monkeypatch.setattr(router, "classify", lambda m: 1 / 0)
    model, category, reason = router.choose("hello")
    assert model == router.FULL_MODEL and "failed" in reason


class FakeClaude:
    """Stands in for the Claude Code process: records what JARVIS sends it."""
    def __init__(self):
        self.sent = []
        self.stdin = self

    def poll(self):
        return None

    def write(self, text):
        self.sent.append(text)

    def flush(self):
        pass


def test_model_switch_is_sent_only_when_it_changes(monkeypatch):
    from jarvis import cloud
    monkeypatch.setattr(cloud, "CODE_MODEL", None)
    brain = agent.AgentBrain("test")
    brain.proc = FakeClaude()
    brain.set_model("default")                 # already the default: nothing sent
    brain.set_model("haiku")
    brain.set_model("haiku")                   # unchanged: nothing sent
    brain.set_model("default")
    switches = [s for s in brain.proc.sent if "set_model" in s]
    assert len(switches) == 2 and '"haiku"' in switches[0] and '"default"' in switches[1]


@pytest.mark.parametrize("message", ["Can you remind me to", "What's the weather in",
                                     "Open the", "Tell me about"])
def test_cut_off_messages_go_to_the_full_model(message):
    assert router.classify(message)[0] == "complex"


@pytest.mark.parametrize("advisor, model", [(True, "sonnet"), (False, None)])
def test_advisor_runs_sonnet_with_opus_advice(monkeypatch, advisor, model):
    from jarvis import cloud
    monkeypatch.setattr(cloud, "CODE_MODEL", None)
    monkeypatch.setattr(cloud, "find_claude_code", lambda: "claude")
    monkeypatch.setattr(cloud, "claude_env", lambda: {})
    monkeypatch.setattr(agent.google_mcp, "is_set_up", lambda: False)
    monkeypatch.setattr(agent, "ADVISOR", advisor)
    launched = []

    def fake_popen(command, **kwargs):
        launched.append(command)
        proc = FakeClaude()
        proc.stdout = proc.stderr = []
        return proc

    monkeypatch.setattr(agent.subprocess, "Popen", fake_popen)
    brain = agent.AgentBrain("test")
    brain.mcp = type("Mcp", (), {"url": "http://127.0.0.1/x"})()
    brain.start()
    command = launched[0]
    assert ("--advisor" in command) == advisor
    assert (command[command.index("--model") + 1] if "--model" in command else None) == model
    brain.set_model("haiku")
    brain.set_model("default")                 # back to the same model it started on
    assert f'"{model or "default"}"' in brain.proc.sent[-1]


def test_a_refused_advisor_is_left_out_next_time(monkeypatch):
    brain = agent.AgentBrain("test")
    proc = FakeClaude()
    proc.stderr = ["Error: the advisor is not available on this model\n"]
    brain._read_errors(proc)
    assert brain.advisor_failed
