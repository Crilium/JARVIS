"""
Docking: real app windows (Chrome, Discord, SolidCraft...) shown inside a widget.

The app keeps running as itself. JARVIS just takes its title bar and frame away,
makes it "belong" to his own window (so it stays just above him, hides when he's
minimised and never covers other programs), and keeps it lined up exactly with the
widget's body while you drag or resize the widget, or move his window. Closing the
widget gives the app back its frame and its old place on screen; the app stays open.

Windows only. With no JARVIS window (terminal mode, or --browser testing) docking
isn't possible and dock() says so.
"""

import ctypes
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
SW_RESTORE, SW_SHOWNOACTIVATE = 9, 4
DWMWA_WINDOW_CORNER_PREFERENCE, DWMWCP_DEFAULT, DWMWCP_DONOTROUND = 33, 0, 1

OWNER = None              # JARVIS's own window (app.py sets it when the window shows)
_lock = threading.Lock()
_docked = {}              # widget id -> {"hwnd", "style", "rect", "box"}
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
    _start_watcher()
    return None


def place(widget_id, box):
    """box: the widget body's (x, y, width, height) in page pixels, plus the
    page's pixel ratio. Moves the app there right away."""
    with _lock:
        d = _docked.get(widget_id)
        if d:
            d["box"] = box
            _move(d)


def _move(d):
    box = d["box"]
    if not box or not OWNER:
        return
    x, y, w, h, scale = box
    origin = wintypes.POINT(0, 0)
    user32.ClientToScreen(OWNER, ctypes.byref(origin))     # page's top-left on screen
    target = (origin.x + round(x * scale), origin.y + round(y * scale),
              max(1, round(w * scale)), max(1, round(h * scale)))
    if d.get("placed") != target:
        user32.SetWindowPos(d["hwnd"], None, *target,
                            SWP_NOACTIVATE | SWP_NOZORDER | SWP_FRAMECHANGED | SWP_SHOWWINDOW)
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
        from . import widgets
        while True:
            time.sleep(0.03)
            with _lock:
                if not _docked:
                    return
                gone = [i for i, d in _docked.items() if not user32.IsWindow(d["hwnd"])]
                for d in _docked.values():
                    try:
                        _move(d)
                    except Exception:
                        log.exception("Couldn't line up a docked app")
            for widget_id in gone:          # the app was closed: close its widget too
                widgets.close(widget_id)
    _watcher = threading.Thread(target=watch, name="docking", daemon=True)
    _watcher.start()
