"""
Widgets: small panels in JARVIS's app window that open and close when you ask.

Built-in widgets (the page draws them itself):
    clock    the time and date
    system   CPU, memory, disk and battery, updated every few seconds
    timers   running timers counting down
    media    play/pause, next, previous and volume buttons
    notes    a notepad that's kept between runs
    chat     the conversation

Any program can also put up its own panel, a "host" widget, with a title and some
text, a list, or label/value rows:

    from jarvis import widgets
    widgets.show("downloads", "Downloads", items=["film.mp4  80%", "song.mp3  done"])
    widgets.close("downloads")

The page only ever shows this content as plain text, never as web code, so a panel
can't run anything even if its words came from a web page or an email.
"""

import threading

from . import face

BUILT_IN = {
    "clock": "Clock", "system": "System", "timers": "Timers",
    "media": "Media", "notes": "Notes", "chat": "Conversation",
}
DEFAULT_OPEN = ["chat"]

_lock = threading.Lock()
_open = {}            # id -> what the page needs to draw it


def _clean(text, limit):
    return str(text if text is not None else "")[:limit]


def show(widget_id, title=None, text="", items=None, rows=None):
    """Open a widget (or update it if it's open). For built-in ids only the id is
    needed; any other id is a host panel showing title + text / items / rows."""
    widget_id = _clean(widget_id, 40).strip().lower().replace(" ", "_")
    if not widget_id:
        return "Error: which widget?"
    if widget_id in BUILT_IN:
        data = {"id": widget_id, "kind": widget_id, "title": BUILT_IN[widget_id]}
    else:
        data = {"id": widget_id, "kind": "host",
                "title": _clean(title or widget_id.replace("_", " ").title(), 60),
                "text": _clean(text, 4000),
                "items": [_clean(i, 300) for i in (items or [])][:40],
                "rows": [[_clean(row[0], 60), _clean(row[1], 200)] for row in (rows or [])
                         if isinstance(row, (list, tuple)) and len(row) == 2][:40]}
    with _lock:
        _open[widget_id] = data
    face._send("widget", {"action": "open", **data})
    return f"Opened the {data['title']} widget."


def close(widget_id="all"):
    """Close one widget, or "all" of them."""
    widget_id = _clean(widget_id, 40).strip().lower().replace(" ", "_")
    with _lock:
        ids = list(_open) if widget_id == "all" else [widget_id] if widget_id in _open else []
        for i in ids:
            _open.pop(i, None)
    for i in ids:
        face._send("widget", {"action": "close", "id": i})
    if not ids:
        return "That widget wasn't open."
    return "Closed all widgets." if widget_id == "all" else f"Closed the {widget_id} widget."


def open_now():
    with _lock:
        return list(_open.values())


def open_defaults():
    for widget_id in DEFAULT_OPEN:
        if widget_id not in _open:
            show(widget_id)


# ---- Tools for the AI ----

def open_widget(name, title=None, text="", items=None):
    return show(name, title, text, items)


def close_widget(name="all"):
    return close(name)


def list_widgets():
    shown = ", ".join(w["id"] for w in open_now()) or "none"
    return f"Built-in widgets: {', '.join(BUILT_IN)}. Open now: {shown}."


FUNCTIONS = {f.__name__: f for f in (open_widget, close_widget, list_widgets)}

TOOLS = [
    {"type": "function", "function": {
        "name": "open_widget",
        "description": "Open a widget panel in JARVIS's app window when the user asks to "
                       "see or show something there: 'show the clock', 'open my notes', "
                       "'show system stats', 'show my timers', 'media controls', 'open the "
                       "chat'. For anything else, open your own panel with any new name and "
                       "a title plus text or a list (e.g. a shopping list, a summary, steps, "
                       "scores). Opening an open one updates it.",
        "parameters": {"type": "object", "properties": {
            "name": {"type": "string",
                     "description": "clock, system, timers, media, notes, chat, or your "
                                    "own short name for a custom panel"},
            "title": {"type": "string", "description": "Custom panels only"},
            "text": {"type": "string", "description": "Custom panels only: plain text"},
            "items": {"type": "array", "items": {"type": "string"},
                      "description": "Custom panels only: a list of lines"}},
            "required": ["name"]}}},
    {"type": "function", "function": {
        "name": "close_widget",
        "description": "Close a widget panel in the app window, or 'all' to clear the screen.",
        "parameters": {"type": "object", "properties": {
            "name": {"type": "string", "description": "The widget's name, or 'all'"}},
            "required": []}}},
    {"type": "function", "function": {
        "name": "list_widgets",
        "description": "Which widgets exist and which are open in the app window.",
        "parameters": {"type": "object", "properties": {}, "required": []}}},
]
