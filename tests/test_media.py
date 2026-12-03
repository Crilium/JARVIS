"""Pausing other audio while JARVIS talks (jarvis/media.py), with fake media apps."""

import pytest

from jarvis import media


@pytest.fixture
def apps(monkeypatch):
    """Fake media apps: name -> status. Pause/play change the status."""
    state = {"spotify": "playing", "chrome": "paused", "vlc": "stopped"}
    monkeypatch.setattr(media, "_sessions", lambda: list(state.items()))
    monkeypatch.setattr(media, "_pause", lambda app: state.__setitem__(app, "paused"))
    monkeypatch.setattr(media, "_play", lambda app: state.__setitem__(app, "playing"))
    monkeypatch.setattr(media, "ENABLED", True)
    monkeypatch.setattr(media, "GRACE_SECONDS", 60)    # tests carry on by hand
    media._paused.clear()
    media._active = False
    yield state
    if media._timer:
        media._timer.cancel()
    media._timer = None


def test_pauses_only_what_is_playing_and_resumes_only_that(apps):
    media.hold()
    assert apps == {"spotify": "paused", "chrome": "paused", "vlc": "stopped"}
    media.release()
    with media._lock:
        media._carry_on()
    assert apps == {"spotify": "playing", "chrome": "paused", "vlc": "stopped"}


def test_leaves_alone_what_the_user_changed_meanwhile(apps):
    media.hold()
    apps["spotify"] = "stopped"          # the user stopped it while he talked
    media.release()
    with media._lock:
        media._carry_on()
    assert apps["spotify"] == "stopped"


def test_talking_again_cancels_the_carry_on(apps):
    media.hold()
    media.release()
    media.hold()                         # next sentence starts within the quiet time
    assert media._timer is None
    media._resume()                      # a late timer firing does nothing
    assert apps["spotify"] == "paused"


def test_off_does_nothing(apps, monkeypatch):
    monkeypatch.setattr(media, "ENABLED", False)
    media.hold()
    assert apps["spotify"] == "playing"


def test_windows_errors_never_break_speech(monkeypatch):
    def broken():
        raise ImportError("no winrt")
    monkeypatch.setattr(media, "_sessions", broken)
    monkeypatch.setattr(media, "ENABLED", True)
    media._active = False
    media.hold()                         # no exception
    with media._lock:
        media._carry_on()
