"""
Docking: real app windows (Chrome, Discord, SolidCraft...) shown inside a widget.

The app keeps running as itself. JARVIS just takes its title bar and frame away,
makes it "belong" to his own window (so it stays just above him, hides when he's
minimised and never covers other programs), and keeps it lined up exactly with the
widget's body while you drag or resize the widget, or move his window. Closing the
widget gives the app back its frame and its old place on screen; the app stays open.

While you drag or resize the widget, the real app is swapped for a picture of it
inside the widget (hold / hide), so the frame and the app move as one piece; the
web page and Windows draw at slightly different moments, so two separate things
can never stay perfectly together. When you let go the app is put in its new place
and shown again.

Windows only. With no JARVIS window (terminal mode, or --browser testing) docking
isn't possible and dock() says so.
"""

import base64
import ctypes
import io
import threading
import time
from ctypes import wintypes

from .log import log

user32 = ctypes.windll.user32
dwm = ctypes.windll.dwmapi
user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.GetWindowLongPtrW.argtypes = (wintypes.HWND, ctypes.c_int)
user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowLongPtrW.argtypes = (wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t)

GWL_STYLE, GWLP_HWNDPARENT = -16, -8
WS_CAPTION, WS_THICKFRAME = 0x00C00000, 0x00040000
WS_MINIMIZE, WS_MAXIMIZE = 0x20000000, 0x01000000
SWP_NOACTIVATE, SWP_NOZORDER, SWP_FRAMECHANGED, SWP_SHOWWINDOW = 0x10, 0x4, 0x20, 0x40
SWP_ASYNCWINDOWPOS = 0x4000      # don't wait for the app to finish each move
VK_LBUTTON = 0x01
SW_HIDE, SW_RESTORE, SW_SHOWNOACTIVATE = 0, 9, 4
REVEAL_DELAY = 0.15       # after letting go, wait for the page's final box
DWMWA_WINDOW_CORNER_PREFERENCE, DWMWCP_DEFAULT, DWMWCP_DONOTROUND = 33, 0, 1

OWNER = None              # JARVIS's own window (app.py sets it when the window shows)
_lock = threading.Lock()
_docked = {}              # widget id -> {"hwnd", "style", "rect", "box"}
_follow = None            # while a widget is dragged or resized: how the app follows the mouse
_watcher = None


def set_owner(hwnd):
    global OWNER
    OWNER = hwnd


def _rect(hwnd):
    r = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return (r.left, r.top, r.right - r.left, r.bottom - r.top)


def _round_corners(hwnd, on):
    value = ctypes.c_int(DWMWCP_DEFAULT if on else DWMWCP_DONOTROUND)
    dwm.DwmSetWindowAttribute(hwnd, DWMWA_WINDOW_CORNER_PREFERENCE,
                              ctypes.byref(value), ctypes.sizeof(value))


def find_window(words, timeout=15.0):
    """The visible top-level window whose title contains any of these words
    (waiting up to timeout seconds for an app that's still starting)."""
    words = [w.lower() for w in words if w]
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def check(hwnd, _):
        if hwnd != OWNER and user32.IsWindowVisible(hwnd) and not user32.GetWindow(hwnd, 4):
            length = user32.GetWindowTextLengthW(hwnd)
            if length:
                buffer = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buffer, length + 1)
                title = buffer.value.lower()
                if any(w in title for w in words):
                    found.append(hwnd)
        return True

    end = time.time() + timeout
    while True:
        found.clear()
        user32.EnumWindows(check, 0)
        if found or time.time() > end:
            return found[0] if found else None
        time.sleep(0.4)


def dock(widget_id, hwnd):
    """Take the app's frame off and attach it to JARVIS's window."""
    if not OWNER:
        return "Apps can only be shown in widgets in JARVIS's own window."
    with _lock:
        for other_id, d in _docked.items():
            if d["hwnd"] == hwnd and other_id != widget_id:
                return "That app is already in another widget."
        if widget_id in _docked:
            return None
        if user32.IsIconic(hwnd) or user32.IsZoomed(hwnd):
            user32.ShowWindow(hwnd, SW_RESTORE)
        style = user32.GetWindowLongPtrW(hwnd, GWL_STYLE)
        _docked[widget_id] = {"hwnd": hwnd, "style": style, "rect": _rect(hwnd), "box": None}
        user32.SetWindowLongPtrW(hwnd, GWL_STYLE, style & ~(WS_CAPTION | WS_THICKFRAME))
        user32.SetWindowLongPtrW(hwnd, GWLP_HWNDPARENT, OWNER)   # stays just above JARVIS
        _round_corners(hwnd, False)                               # square, like the widget
        user32.SetWindowPos(hwnd, None, 0, 0, 0, 0, SWP_NOACTIVATE | SWP_NOZORDER |
                            SWP_FRAMECHANGED | 0x1 | 0x2)       # apply the new frame now
    _start_watcher()
    return None


def place(widget_id, box):
    """box: the widget body's (x, y, width, height) in page pixels, plus the
    page's pixel ratio. Moves the app there right away."""
    with _lock:
        d = _docked.get(widget_id)
        if d:
            d["box"] = box
            if not (_follow and _follow["id"] == widget_id):
                _move(d)


def follow_mouse(widget_id, plan):
    """The user started dragging or resizing an app widget. Rather than waiting for
    the page to report every step (which lags), the app follows the mouse directly
    until the button is let go. plan (page pixels): mode "move" or "resize"; the
    widget body's box (x, y, w, h); the mouse position (mx, my); bounds for a move
    (min_x, max_x, min_y, max_y, as the page keeps the widget on screen); minimum
    size for a resize (min_w, min_h); and the page's pixel ratio (scale)."""
    global _follow
    with _lock:
        if widget_id in _docked:
            _follow = {"id": widget_id, **plan}


def hold(widget_id):
    """A picture of the docked app (a JPEG data URL), for the page to show in the
    widget while it's dragged. The app keeps following the mouse until hide()."""
    from . import desktop
    with _lock:
        d = _docked.get(widget_id)
    if not d or not user32.IsWindow(d["hwnd"]):
        return None
    image, _ = desktop._capture(d["hwnd"])
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=85)
    return "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode()


def hide(widget_id):
    """The page is showing the picture now: hide the real app until the drag ends."""
    with _lock:
        d = _docked.get(widget_id)
        if d and not d.get("hidden"):
            d["hidden"], d["let_go"] = True, None
            user32.ShowWindow(d["hwnd"], SW_HIDE)
    _start_watcher()


def _reveal(widget_id, d):
    """Put the app in its final place and show it again (called with _lock held)."""
    from . import widgets
    d["hidden"] = False
    d.pop("placed", None)
    _move(d)
    user32.ShowWindow(d["hwnd"], SW_SHOWNOACTIVATE)
    widgets.app_shown(widget_id)


def _origin():
    origin = wintypes.POINT(0, 0)
    user32.ClientToScreen(OWNER, ctypes.byref(origin))     # page's top-left on screen
    return origin


def _followed_box(d):
    """Where the dragged widget's body is now, from the mouse."""
    f, origin, cursor = _follow, _origin(), wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(cursor))
    scale = f["scale"]
    dx = (cursor.x - origin.x) / scale - f["mx"]
    dy = (cursor.y - origin.y) / scale - f["my"]
    x, y, w, h = f["x"], f["y"], f["w"], f["h"]
    if f["mode"] == "move":
        x = x + max(f["min_x"], min(dx, f["max_x"]))
        y = y + max(f["min_y"], min(dy, f["max_y"]))
    else:
        w, h = max(f["min_w"], w + dx), max(f["min_h"], h + dy)
    return (x, y, w, h, scale)


def _move(d, box=None):
    box = box or d["box"]
    if not box or not OWNER or d.get("hidden"):
        return
    x, y, w, h, scale = box
    origin = _origin()
    target = (origin.x + round(x * scale), origin.y + round(y * scale),
              max(1, round(w * scale)), max(1, round(h * scale)))
    if d.get("placed") != target:
        user32.SetWindowPos(d["hwnd"], None, *target, SWP_NOACTIVATE | SWP_NOZORDER |
                            SWP_SHOWWINDOW | SWP_ASYNCWINDOWPOS)
        d["placed"] = target


def undock(widget_id):
    """Give the app its frame and old place back (it keeps running)."""
    with _lock:
        d = _docked.pop(widget_id, None)
    if not d:
        return
    hwnd = d["hwnd"]
    if not user32.IsWindow(hwnd):
        return
    user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)       # in case it was mid-drag
    user32.SetWindowLongPtrW(hwnd, GWLP_HWNDPARENT, 0)
    user32.SetWindowLongPtrW(hwnd, GWL_STYLE, d["style"] & ~(WS_MINIMIZE | WS_MAXIMIZE))
    _round_corners(hwnd, True)
    user32.SetWindowPos(hwnd, None, *d["rect"], SWP_NOACTIVATE | SWP_NOZORDER |
                        SWP_FRAMECHANGED | SWP_SHOWWINDOW)


def undock_all():
    for widget_id in list(_docked):
        undock(widget_id)


def docked_ids():
    with _lock:
        return list(_docked)


def _start_watcher():
    """Keep docked apps lined up when JARVIS's window moves or resizes, and notice
    apps that were closed."""
    global _watcher
    if _watcher and _watcher.is_alive():
        return

    def watch():
        global _follow
        from . import widgets
        while True:
            time.sleep(0.004 if _follow else 0.03)       # quick while being dragged
            with _lock:
                if not _docked:
                    return
                gone = [i for i, d in _docked.items() if not user32.IsWindow(d["hwnd"])]
                button_down = user32.GetAsyncKeyState(VK_LBUTTON) & 0x8000
                if _follow and not button_down:
                    _follow = None              # let go: the page's last report wins
                for widget_id, d in _docked.items():
                    if d.get("hidden") and not button_down:
                        d["let_go"] = d.get("let_go") or time.time()
                        if time.time() - d["let_go"] > REVEAL_DELAY:
                            _reveal(widget_id, d)
                for widget_id, d in _docked.items():
                    try:
                        following = _follow and _follow["id"] == widget_id
                        _move(d, _followed_box(d) if following else None)
                    except Exception:
                        log.exception("Couldn't line up a docked app")
            for widget_id in gone:          # the app was closed: close its widget too
                widgets.close(widget_id)
    _watcher = threading.Thread(target=watch, name="docking", daemon=True)
    _watcher.start()
