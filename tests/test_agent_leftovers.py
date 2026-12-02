"""A request abandoned part-way must not leave Claude's late output behind, or
the NEXT request would take it as its answer and end in silence."""

import json
import queue

import pytest

from jarvis import agent


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(agent, "REQUEST_TIME_LIMIT", 2)   # fail fast, don't hang
    monkeypatch.setattr(agent.AgentBrain, "restart", lambda self: None)


class FakeProc:
    """Stands in for Claude Code: answers each message with the next script."""
    def __init__(self, brain=None):
        self.sent, self.scripts, self.brain = [], [], brain
        self.stdin = self

    def write(self, line):
        self.sent.append(json.loads(line))
        if self.sent[-1]["type"] == "user" and self.scripts:
            for item in self.scripts.pop(0):
                self.brain.events.put(item)

    def flush(self):
        pass

    def poll(self):
        return None                      # still running


def make_brain():
    brain = agent.AgentBrain("prompt")
    brain.proc = FakeProc(brain)
    return brain


def event(brain, kind, **data):
    return ("event", dict(type=kind, **data), brain.proc)


def text(brain, words):
    return event(brain, "stream_event", event={
        "type": "content_block_delta", "delta": {"type": "text_delta", "text": words}})


def test_abandoned_request_is_stopped_and_its_leftovers_thrown_away():
    brain = make_brain()
    brain.proc.scripts.append([text(brain, "First answer")])
    answers = brain.ask("first")
    assert next(answers) == ("text", "First answer")
    answers.close()                      # e.g. an error while acting on it
    assert brain.unfinished
    assert brain.proc.sent[-1]["request"]["subtype"] == "interrupt"

    # Claude's late output for the first request, then the real second answer
    late_tool = queue.Queue()
    brain.events.put(text(brain, "...rest of the first answer"))
    brain.events.put(("tool", "open_app", {}, late_tool))
    brain.events.put(event(brain, "result"))
    brain.proc.scripts.append([text(brain, "Second answer"), event(brain, "result")])
    got = list(brain.ask("second"))
    assert got == [("text", "Second answer")]
    assert late_tool.get_nowait().startswith("Not done")   # never acted on
    assert not brain.unfinished


def test_finished_request_leaves_nothing_to_clear():
    brain = make_brain()
    brain.proc.scripts.append([event(brain, "result", is_error=True, result="boom")])
    try:
        list(brain.ask("hello"))
    except agent.AgentError:
        pass
    assert not brain.unfinished          # Claude did finish (with an error)


def test_output_from_an_old_session_is_ignored():
    brain = make_brain()
    old = FakeProc()
    brain.proc.scripts.append([("event", {"type": "result"}, old),   # from before a restart
                               text(brain, "Hello"), event(brain, "result")])
    assert list(brain.ask("hi")) == [("text", "Hello")]
