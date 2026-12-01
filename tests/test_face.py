"""The face hook, and JARVIS running fine with or without the (temporary) orb."""

import sys

import main
from jarvis import face


def test_face_does_nothing_without_a_listener():
    face.state("thinking")          # must not raise with no face connected
    face.level(0.5, 0.2)
    face.state("idle")


def test_face_sends_states_and_levels_to_listeners():
    seen = []
    listener = lambda event, data: seen.append((event, data))
    face.connect(listener)
    try:
        face.state("listening")
        face.state("listening")     # unchanged: not sent twice
        face.level(0.3, 0.1)
    finally:
        face.disconnect(listener)
        face.state("idle")
    assert seen[1:] == [("state", "listening"), ("level", (0.3, 0.1))]


def test_a_broken_face_never_breaks_jarvis():
    def broken(event, data):
        raise RuntimeError("face crashed")
    face.connect(broken)
    try:
        face.state("thinking")      # must not raise
    finally:
        face.disconnect(broken)
        face.state("idle")


def test_jarvis_runs_without_the_orb_folder(monkeypatch):
    monkeypatch.setitem(sys.modules, "orb", None)    # as if the folder were deleted
    main.start_orb()                                  # must not raise


def test_orb_page_is_served():
    import urllib.request
    import orb
    url = orb.start(face, ".", open_window=False)
    page = urllib.request.urlopen(url, timeout=5).read().decode()
    script = urllib.request.urlopen(url + "orb.js", timeout=5).read().decode()
    assert "createOrb" in page and "setLevel" in script


def test_memory_changes_reach_the_face(fresh_memory):
    seen = []
    listener = lambda event, data: seen.append((event, data))   # noqa: E731
    face.connect(listener)
    try:
        fresh_memory.remember("The user drives a red bike", category="about_user",
                              tags=["bike"])
        fresh_memory.remember("The bike needs new brakes", tags=["bike", "brakes"],
                              related_to=["#1"])
        fresh_memory.recall("bike")
        fresh_memory.link_memories(["#1", "#2"])
        fresh_memory.forget(["#2"])
        face.tool("mcp__jarvis__open_app")
    finally:
        face.disconnect(listener)
    kinds = [(data["kind"] if event == "memory" else event) for event, data in seen
             if event in ("memory", "tool")]
    assert kinds == ["saved", "saved", "recalled", "linked", "forgotten", "tool"]
    second = [d for e, d in seen if e == "memory"][1]["data"]
    assert second["id"] == 2 and second["links"] == [1]
    assert seen[-1] == ("tool", "open_app")


def test_the_whole_graph_for_the_constellation(fresh_memory):
    fresh_memory.remember("The user has a cat called Mo", category="about_user", tags=["cat"])
    fresh_memory.remember("Mo needs her jabs in May", tags=["cat", "vet"], related_to=["#1"])
    graph = fresh_memory.graph()
    assert [n["id"] for n in graph["nodes"]] == [1, 2]
    assert graph["links"] == [[1, 2]] or graph["links"] == [[2, 1]]
    assert graph["nodes"][0]["age"] == 0
