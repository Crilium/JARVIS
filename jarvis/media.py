"""
Pauses music and videos playing on this PC while JARVIS talks, and carries
them on when he's done (setting pause_media).

It uses Windows' own media controls (the ones in the volume pop-up), so it
works with Spotify, browsers, the Media Player and most other apps. Only what
was actually playing is paused, and only that is resumed afterwards; if the
user stopped something themselves in the meantime, it stays stopped.

voice.py calls hold() when a clip starts playing and release() when it ends.
Resuming waits a moment, so music doesn't blip back on between sentences.
"""

import asyncio
import threading

from .log import log

ENABLED = True       # the pause_media setting
GRACE_SECONDS = 1.0  # quiet time after JARVIS stops talking before music carries on

_lock = threading.Lock()
_paused = []         # the apps JARVIS paused, to carry on afterwards
_active = False      # True while he's talking (or about to carry on talking)
_timer = None        # the pending "carry on" timer
_warned = False


# ==========================================
# DECIDING (plain functions, easy to test)
# ==========================================
# A session is (app id, status), status being "playing", "paused" or other.

def to_pause(sessions):
    """The apps that are playing right now."""
    return [app for app, status in sessions if status == "playing"]


def to_resume(paused, sessions):
    """The apps JARVIS paused that are still paused (not stopped or restarted by the user)."""
    now = dict(sessions)
    return [app for app in paused if now.get(app) == "paused"]


# ==========================================
# TALKING TO WINDOWS
# ==========================================

def _manager():
    from winrt.windows.media.control import \
        GlobalSystemMediaTransportControlsSessionManager as Manager
    return asyncio.run(_await(Manager.request_async()))


async def _await(operation):
    return await operation


def _status_name(status):
    return getattr(status, "name", str(status)).lower()


def _sessions():
    return [(s.source_app_user_model_id, _status_name(s.get_playback_info().playback_status))
            for s in _manager().get_sessions()]


def _control(app, action):
    for s in _manager().get_sessions():
        if s.source_app_user_model_id == app:
            asyncio.run(_await(getattr(s, action)()))


def _pause(app):
    _control(app, "try_pause_async")


def _play(app):
    _control(app, "try_play_async")


def _warn(error):
    global _warned
    if not _warned:
        _warned = True
        log.warning("Couldn't pause other audio while talking: %s", error)


# ==========================================
# HOLD / RELEASE (called by voice.py)
# ==========================================

def hold():
    """JARVIS is starting to talk: pause whatever is playing."""
    global _active, _timer
    with _lock:
        if _timer:
            _timer.cancel()       # still talking: don't carry on yet
            _timer = None
        if _active:
            return
        _active = True
        if not ENABLED:
            return
        try:
            for app in to_pause(_sessions()):
                _pause(app)
                _paused.append(app)
        except Exception as error:
            _warn(error)


def release():
    """JARVIS stopped talking: carry on the paused audio after a short quiet moment."""
    global _timer
    with _lock:
        if _timer:
            _timer.cancel()
        _timer = threading.Timer(GRACE_SECONDS, _resume)
        _timer.daemon = True
        _timer.start()


def _resume():
    with _lock:
        if _timer is not threading.current_thread():
            return                # he started talking again in the meantime
        _carry_on()


def _carry_on():
    """Carry on what JARVIS paused (called with _lock held)."""
    global _active, _timer
    _active = False
    _timer = None
    apps, _paused[:] = list(_paused), []
    if not apps:
        return
    try:
        for app in to_resume(apps, _sessions()):
            _play(app)
    except Exception as error:
        _warn(error)
