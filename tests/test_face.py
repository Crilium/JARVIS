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
