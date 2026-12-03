"""Live status for the PhoneBox panel: pushes JARVIS's state and last reply to the phone.

Talks to the local PhoneBox agent (127.0.0.1:8765). If the agent isn't running, every call
quietly does nothing, so JARVIS works the same without a phone.
"""
import json
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:8765"
TIMEOUT = 2


def _post(path, body):
    data = body.encode("utf-8") if isinstance(body, str) else json.dumps(body).encode("utf-8")
    headers = {} if isinstance(body, str) else {"Content-Type": "application/json"}
    request = urllib.request.Request(BASE + path, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT):
            return True
    except (urllib.error.URLError, OSError):
        return False


_reply_parts = []


def _listener(event, data):
    """Called by face.py: forwards JARVIS's state and his reply to the phone."""
    if event == "state":
        push_state(data)
    elif event == "said":
        _reply_parts.append(data)
    elif event == "said_end" and _reply_parts:
        push_reply("".join(_reply_parts))
        _reply_parts.clear()


def start():
    """Connect the phone panel to JARVIS. Safe to call even with no phone."""
    from jarvis import face
    face.connect(_listener)


def push_state(state):
    """Show JARVIS's state (idle, listening, thinking, speaking) as a value on the panel."""
    return _post("/api/push/jarvis_state?ttl=86400", state)


def push_reply(text):
    """Show the last thing JARVIS said, shortened to fit the panel."""
    text = " ".join(str(text).split())
    return _post("/api/push/jarvis_reply?ttl=3600", text[:140])
