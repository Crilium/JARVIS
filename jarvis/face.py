"""
JARVIS's face: the hook any visual front end plugs into.

JARVIS reports what he's doing here; a face (the temporary orb in ../orb, or one
you build) listens. With no face connected, everything here does nothing.

    state(name)      "idle" (waiting for his name), "listening", "thinking",
                     "speaking"
    level(bass, mid) how loud his voice is right now, 0..1 each (low and middle
                     frequencies), about 30 times a second while he speaks

To build your own face:  face.connect(my_listener)  where my_listener(event, data)
receives ("state", "thinking") or ("level", (0.4, 0.2)).
"""

import threading

_listeners = []
_lock = threading.Lock()
current = "idle"


def connect(listener):
    with _lock:
        _listeners.append(listener)
    try:
        listener("state", current)      # tell the new face what he's doing now
    except Exception:
        pass                            # a broken face must never break JARVIS


def disconnect(listener):
    with _lock:
        if listener in _listeners:
            _listeners.remove(listener)


def _send(event, data):
    with _lock:
        listeners = list(_listeners)
    for listener in listeners:
        try:
            listener(event, data)
        except Exception:
            pass                        # a broken face must never break JARVIS


def state(name):
    global current
    if name != current:
        current = name
        _send("state", name)


def level(bass, mid=0.0):
    if _listeners:
        _send("level", (round(float(bass), 3), round(float(mid), 3)))
