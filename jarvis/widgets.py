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

Real apps can be put in a widget too ("show Chrome in a widget"): see
docking.py. The app sits in a frame window of its own drawn in the same style,
not on the page, so dragging it is as smooth as moving any window.

The page only ever shows this content as plain text, never as web code, so a panel
can't run anything even if its words came from a web page or an email.
"""

import os
import threading

from . import face, profile

BUILT_IN = {
    "clock": "Clock", "system": "System", "timers": "Timers",
    "media": "Media", "notes": "Notes", "chat": "Conversation",
}
DEFAULT_OPEN = ["chat"]

_lock = threading.Lock()
_open = {}            # id -> what the page needs to draw it
_boxes = {}           # id -> [x, y, w, h] where it is, in page pixels
_page = [0, 0]        # the page's width and height (0 until the window has shown)


# ==========================================
# PLACES AND SNAPPING (the page's widgets.js does the same sums)
# ==========================================
# Sizes are in page pixels; app frames (docking.py) pass s, the screen's scale,
# to work in real screen pixels instead.

MARGINS = (8, 56, 8, 104)  # free space kept at the left, top (header), right, bottom (typing box)
SNAP = 14                  # an edge this close to another one jumps onto it
GAP = 6                    # space left between widgets that snap side by side
EDGE = 6                   # dragging this close to the window's edge snaps it to a half/quarter

# Named places, as (left, top, width, height) fractions of the free space
SPOTS = {
    "full": (0, 0, 1, 1), "left": (0, 0, .5, 1), "right": (.5, 0, .5, 1),
    "top": (0, 0, 1, .5), "bottom": (0, .5, 1, .5),
    "top_left": (0, 0, .5, .5), "top_right": (.5, 0, .5, .5),
    "bottom_left": (0, .5, .5, .5), "bottom_right": (.5, .5, .5, .5),
    "left_third": (0, 0, 1 / 3, 1), "middle_third": (1 / 3, 0, 1 / 3, 1),
    "right_third": (2 / 3, 0, 1 / 3, 1), "center": (.2, .1, .6, .8),
}


def area(width, height, s=1.0):
    """The free space widgets can fill: (left, top, right, bottom)."""
    left, top, right, bottom = (round(m * s) for m in MARGINS)
    return (left, top, max(left + 1, width - right), max(top + 1, height - bottom))


def spot_box(fractions, free, s=1.0):
    """The box for a place given as fractions of the free space, with a small gap
    where it meets a neighbour (like Windows' snap layouts)."""
    fx, fy, fw, fh = fractions
    x0, y0, x1, y1 = free
    W, H, half = x1 - x0, y1 - y0, round(GAP * s / 2)
    left, top = x0 + round(fx * W), y0 + round(fy * H)
    right, bottom = x0 + round((fx + fw) * W), y0 + round((fy + fh) * H)
    left += half if fx > 0 else 0
    top += half if fy > 0 else 0
    right -= half if fx + fw < 1 else 0
    bottom -= half if fy + fh < 1 else 0
    return [left, top, max(1, right - left), max(1, bottom - top)]


def edge_spot(x, y, width, height, s=1.0):
    """Which place a widget dragged to page point x, y snaps into when let go
    there, like Windows: an edge gives a half (the top fills everything), near a
    corner a quarter. None when it isn't at an edge."""
    edge, corner = EDGE * s, height * 0.25
    if x <= edge or x >= width - edge:
        side = "left" if x <= edge else "right"
        if y < corner:
            return f"top_{side}"
        if y > height - corner:
            return f"bottom_{side}"
        return side
    if y <= edge:
        return "full"
    return None


def _nearest(value, targets, reach):
    best = None
    for target in targets:
        if abs(value - target) <= reach and (best is None or abs(value - target) < abs(best)):
            best = target - value
    return best


def _edges(box, others, free, s, horizontal):
    """Edges box can snap onto along one direction: the free space's sides, and
    each nearby widget's sides (beside it, with a gap, or lined up with it)."""
    gap, reach = round(GAP * s), round(SNAP * s)
    i = 0 if horizontal else 1
    j = 1 - i
    starts, ends = [free[i]], [free[i + 2]]
    for o in others:
        if o[j] - reach - gap < box[j] + box[j + 2] and box[j] < o[j] + o[j + 2] + reach + gap:
            starts += [o[i] + o[i + 2] + gap, o[i]]
            ends += [o[i] - gap, o[i] + o[i + 2]]
    return starts, ends, reach


def snap_move(box, others, free, s=1.0):
    """Nudge a widget being dragged so its edges stick to nearby edges."""
    box = list(box)
    for i in (0, 1):
        starts, ends, reach = _edges(box, others, free, s, i == 0)
        a = _nearest(box[i], starts, reach)
        b = _nearest(box[i] + box[i + 2], ends, reach)
        if a is not None and (b is None or abs(a) <= abs(b)):
            box[i] += a
        elif b is not None:
            box[i] += b
    return box


def snap_resize(box, others, free, s=1.0, min_w=200, min_h=110):
    """Stretch the right and bottom edges of a widget being resized onto nearby edges."""
    box = list(box)
    for i, least in ((0, min_w * s), (1, min_h * s)):
        _, ends, reach = _edges(box, others, free, s, i == 0)
        b = _nearest(box[i] + box[i + 2], ends, reach)
        if b is not None and box[i + 2] + b >= least:
            box[i + 2] += b
    return box


def set_boxes(page_boxes, size=None):
    """The page reports where its own widgets are (and its size)."""
    with _lock:
        for widget_id in [i for i in _boxes if _open.get(i, {}).get("kind") != "app"]:
            del _boxes[widget_id]
        for widget_id, box in (page_boxes or {}).items():
            if widget_id in _open and isinstance(box, (list, tuple)) and len(box) == 4:
                _boxes[widget_id] = [round(float(v)) for v in box]
        if size and len(size) == 2:
            _page[:] = [int(size[0]), int(size[1])]


def boxes(kind=None, skip=None):
    """Where the open widgets are (page pixels): all, or only "app" or "page" ones."""
    with _lock:
        return {i: list(b) for i, b in _boxes.items() if i != skip and (
            kind is None or (_open.get(i, {}).get("kind") == "app") == (kind == "app"))}


def set_box(widget_id, box):
    with _lock:
        _boxes[widget_id] = [round(v) for v in box]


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


def show_app(name):
    """Open an app (if it isn't already) and show its window inside a widget."""
    from . import docking, tools
    name = _clean(name, 60).strip()
    if not docking.OWNER:
        return "Apps can only be shown in widgets in JARVIS's own window."
    widget_id = "app_" + "".join(c for c in name.lower() if c.isalnum())[:30]
    match = tools._find_app(name)
    words = [match, name] if match else [name]
    hwnd = docking.find_window(words, timeout=0)
    if not hwnd:
        opened = tools.open_app(name)
        if opened.startswith("I couldn't"):
            return opened
        hwnd = docking.find_window(words, timeout=15)
    if not hwnd:
        return f"{match or name} didn't open a window I could find."
    data = {"id": widget_id, "kind": "app", "title": _clean(match or name, 60)}
    with _lock:
        _open.setdefault(widget_id, data)
    problem = docking.dock(widget_id, hwnd, data["title"])
    if problem:
        with _lock:
            if widget_id not in docking.docked_ids():
                _open.pop(widget_id, None)
        return problem
    face._send("widget", {"action": "open", **data})
    return f"{data['title']} is on screen in a widget."


def close(widget_id="all"):
    """Close one widget, or "all" of them. App widgets give the app back its own
    window (the app keeps running)."""
    widget_id = _clean(widget_id, 40).strip().lower().replace(" ", "_")
    with _lock:
        ids = list(_open) if widget_id == "all" else [widget_id] if widget_id in _open else []
        apps = [i for i in ids if _open[i]["kind"] == "app"]
        for i in ids:
            _open.pop(i, None)
            _boxes.pop(i, None)
    if apps:
        from . import docking
        for i in apps:
            docking.undock(i)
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


def _find(name):
    """The open widget the user means: by id ('app_chrome'), app or title ('Chrome')."""
    wanted = _clean(name, 60).strip().lower().replace(" ", "_")
    squashed = "".join(c for c in wanted if c.isalnum())
    with _lock:
        for widget_id, data in _open.items():
            if wanted in (widget_id, data["title"].lower().replace(" ", "_"),
                          "app_" + squashed) or (squashed and squashed == widget_id[4:]):
                return widget_id, data
    return None, None


def arrange(name, spot=None, x=None, y=None, width=None, height=None):
    """Move and/or resize an open widget: to a named place (left, right, top_left,
    full...), or to x, y, width, height given as percentages of the free space."""
    widget_id, data = _find(name)
    if not widget_id:
        return f"There's no open widget called {name}."
    with _lock:
        page_w, page_h = _page
    if not page_w:
        return "Widgets can only be moved while JARVIS's window is showing."
    free = area(page_w, page_h)
    spot = (spot or "").strip().lower().replace(" ", "_").replace("-", "_")
    spot = {"maximize": "full", "maximise": "full", "fill": "full", "middle": "center",
            "centre": "center", "left_half": "left", "right_half": "right"}.get(spot, spot)
    if spot:
        if spot not in SPOTS:
            return f"Places I know: {', '.join(SPOTS)}."
        box = spot_box(SPOTS[spot], free)
    else:
        old = boxes().get(widget_id)
        if not old and None in (x, y, width, height):
            return "Give a place (like left or top_right) or all of x, y, width and height."
        W, H = free[2] - free[0], free[3] - free[1]
        box = list(old) if old else [free[0], free[1], W, H]
        if width is not None:
            box[2] = round(W * float(width) / 100)
        if height is not None:
            box[3] = round(H * float(height) / 100)
        if x is not None:
            box[0] = free[0] + round(W * float(x) / 100)
        if y is not None:
            box[1] = free[1] + round(H * float(y) / 100)
        box[2], box[3] = max(200, min(box[2], W)), max(110, min(box[3], H))
        box[0] = max(free[0], min(box[0], free[2] - box[2]))
        box[1] = max(free[1], min(box[1], free[3] - box[3]))
    if data["kind"] == "app":
        from . import docking
        problem = docking.place(widget_id, box)
        if problem:
            return problem
    else:                       # (an app widget reports its own box: it may not fit)
        face._send("widget", {"action": "place", "id": widget_id, "box": box})
        set_box(widget_id, box)
    return f"Moved the {data['title']} widget."


# ---- The notepad (the notes widget shows it) ----

def _notes_path():
    # The notepad is Aaron's notes file (Documents\JARVIS Notes.md), so the widget
    # and the file are the same thing. JARVIS_NOTES_FILE overrides it; with a
    # custom JARVIS_DATA folder (tests) it stays in that folder.
    custom = os.environ.get("JARVIS_NOTES_FILE")
    if custom:
        return custom
    if os.environ.get("JARVIS_DATA"):
        return profile.data_file("notes.txt")
    docs = os.path.join(os.path.expanduser("~"), "Documents")
    os.makedirs(docs, exist_ok=True)
    return os.path.join(docs, "JARVIS Notes.md")


def read_notes():
    if not os.path.isfile(_notes_path()):
        return ""
    with open(_notes_path(), encoding="utf-8") as f:
        return f.read()


def save_notes(text):
    with open(_notes_path(), "w", encoding="utf-8") as f:
        f.write(str(text)[:100_000])


# ---- Tools for the AI ----

def arrange_widget(name, spot=None, x=None, y=None, width=None, height=None):
    return arrange(name, spot, x, y, width, height)


def notes_read():
    return read_notes() or "The notepad is empty."


def notes_write(text, mode="append"):
    text = str(text or "")
    if mode == "append":
        old = read_notes()
        text = (old.rstrip("\n") + "\n" + text) if old.strip() else text
    save_notes(text)
    face._send("widget", {"action": "refresh", "id": "notes"})
    return "Saved to the notepad."

def open_widget(name, title=None, text="", items=None):
    return show(name, title, text, items)


def show_app_in_widget(app):
    return show_app(app)


def close_widget(name="all"):
    return close(name)


def list_widgets():
    where = boxes()
    shown = ", ".join(w["id"] + (" at x,y,w,h " + ",".join(map(str, where[w["id"]]))
                                 if w["id"] in where else "") for w in open_now()) or "none"
    with _lock:
        size = "x".join(map(str, _page))
    return (f"Built-in widgets: {', '.join(BUILT_IN)}. Open now: {shown} "
            f"(page pixels; the page is {size}).")


FUNCTIONS = {f.__name__: f for f in (open_widget, close_widget, list_widgets,
                                         show_app_in_widget, arrange_widget,
                                         notes_read, notes_write)}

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
        "name": "show_app_in_widget",
        "description": "Show a real app (Chrome, Discord, SolidCraft, Spotify, Notepad...) "
                       "INSIDE a widget in JARVIS's window, opening it first if needed. Use "
                       "when the user asks to open/show/put an app in a widget, on the HUD, "
                       "or 'in here'. Plain 'open Chrome' still uses open_app. close_widget "
                       "with the widget's name (e.g. 'app_chrome') gives the app back its "
                       "own window; the app stays open. The app inside is still a normal "
                       "window: use it with operate_app, click_by_sight, list_controls "
                       "etc. and its usual name (e.g. window='Chrome').",
        "parameters": {"type": "object", "properties": {
            "app": {"type": "string", "description": "App name, e.g. 'Chrome', 'Discord'"}},
            "required": ["app"]}}},
    {"type": "function", "function": {
        "name": "close_widget",
        "description": "Close a widget panel in the app window, or 'all' to clear the screen.",
        "parameters": {"type": "object", "properties": {
            "name": {"type": "string", "description": "The widget's name, or 'all'"}},
            "required": []}}},
    {"type": "function", "function": {
        "name": "arrange_widget",
        "description": "Move and/or resize an open widget (built-in, custom or an app "
                       "widget), like Windows snap: 'put Chrome on the left', 'clock in the "
                       "top right', 'make the notes full screen', 'notes and chat side by "
                       "side' (one call each). Use spot for named places, or x/y/width/"
                       "height as percentages of the free space (leave out what shouldn't "
                       "change, e.g. only width to make it wider).",
        "parameters": {"type": "object", "properties": {
            "name": {"type": "string", "description": "The widget: e.g. 'notes', 'chat', "
                                                      "'Chrome' or 'app_chrome'"},
            "spot": {"type": "string", "enum": list(SPOTS)},
            "x": {"type": "number", "description": "Left edge, % of the free space"},
            "y": {"type": "number", "description": "Top edge, % of the free space"},
            "width": {"type": "number", "description": "% of the free space's width"},
            "height": {"type": "number", "description": "% of the free space's height"}},
            "required": ["name"]}}},
    {"type": "function", "function": {
        "name": "notes_read",
        "description": "Read what's on the notepad (the notes widget).",
        "parameters": {"type": "object", "properties": {}, "required": []}}},
    {"type": "function", "function": {
        "name": "notes_write",
        "description": "Write on the notepad (the notes widget); it updates on screen. "
                       "mode 'append' adds a line at the end, 'replace' rewrites it all "
                       "(read it first and keep what the user didn't ask to remove).",
        "parameters": {"type": "object", "properties": {
            "text": {"type": "string"},
            "mode": {"type": "string", "enum": ["append", "replace"]}},
            "required": ["text"]}}},
    {"type": "function", "function": {
        "name": "list_widgets",
        "description": "Which widgets exist and which are open in the app window.",
        "parameters": {"type": "object", "properties": {}, "required": []}}},
]
