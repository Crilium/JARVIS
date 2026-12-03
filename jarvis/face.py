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


# ---- The conversation, for a transcript (faces that don't show text ignore these) ----

def heard(text):
    """What the user said or typed."""
    _send("heard", text)


def said(piece):
    """Part of JARVIS's reply, as it's written (mood tags already removed)."""
    if piece:
        _send("said", piece)


def said_done():
    """JARVIS finished a reply (or a part of one, before an action)."""
    _send("said_end", None)


def ask(question):
    """A yes/no question waiting for the user (show Yes/No buttons); None = answered."""
    _send("ask", question)


def ui(prefs):
    """The window's sound and animation settings changed: {"sounds", "volume", "animations"}."""
    _send("ui", prefs)


def note(text):
    """A small status line, e.g. "(quick model)" or "Interrupted"."""
    _send("note", text)


# ---- Memory and actions, for faces that show JARVIS's mind (the constellation) ----

def memory(kind, data):
    """Something happened in his memory:
        ("saved",     {"id", "text", "category", "importance", "links": [ids]})
        ("recalled",  [ids])          remembered (searched for, or reminded of)
        ("linked",    [ids])          these were connected
        ("forgotten", [ids])"""
    if _listeners and data:
        _send("memory", {"kind": kind, "data": data})


def tool(name):
    """He's using a tool (an action on the PC, a search, a memory...)."""
    if _listeners:
        _send("tool", name.split("__")[-1])


# ---- What he's doing for the current request (activity.py), shown live ----

def request(phase, summary=""):
    """phase: "start", "waiting" (for the user's OK), "resumed" or "end"."""
    _send("request", {"phase": phase, "summary": summary})


def step(step_id, label):
    _send("step", {"id": step_id, "label": label})


def step_done(step_id, outcome, detail=""):
    """outcome: "ok", "failed" or "skipped"."""
    _send("step_done", {"id": step_id, "outcome": outcome, "detail": detail})
