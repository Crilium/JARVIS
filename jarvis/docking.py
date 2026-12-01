"""
Docking: real app windows (Chrome, Discord, SolidCraft...) shown inside a widget.

The app keeps running as itself. JARVIS takes its title bar and frame away and
puts it inside a frame of his own: a small see-through window drawn in the same
style as the widgets on his page (cyan name tab, close button, resize corner).

Both are real windows, moved by Windows in the same step, so the frame and the app
always stay together while you drag or resize: the page isn't involved at all, and
the page and Windows never get the chance to draw at different moments.

The chain of "belonging" keeps everything in order: the app belongs to its frame
(so it's always just above it) and the frame belongs to JARVIS's window (so both
stay just above him, hide when he's minimised, and never cover other programs).
Closing the widget gives the app its own frame and old place back; it stays open.

All the window work happens on one thread of its own (the "frames" thread), which
also runs the frames' mouse handling and a timer that keeps everything lined up
when JARVIS's window moves.

Windows only. With no JARVIS window (terminal mode, or --browser testing) docking
isn't possible and dock() says so.
"""

import ctypes
import json
import os
import queue
import threading
import time
from ctypes import wintypes

from .log import log

# Our own copies of the Windows functions, so the argument types set here can't
# affect other modules (desktop.py uses ctypes.windll.user32 directly)
_u = ctypes.WinDLL("user32", use_last_error=True)
_g = ctypes.WinDLL("gdi32")
_dwm = ctypes.WinDLL("dwmapi")
_k = ctypes.WinDLL("kernel32")

HWND, UINT, INT = wintypes.HWND, wintypes.UINT, ctypes.c_int
LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, HWND, UINT, wintypes.WPARAM, wintypes.LPARAM)


class WNDCLASSW(ctypes.Structure):
    _fields_ = [("style", UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", INT),
                ("cbWndExtra", INT), ("hInstance", wintypes.HINSTANCE),
                ("hIcon", ctypes.c_void_p), ("hCursor", ctypes.c_void_p),
                ("hbrBackground", ctypes.c_void_p), ("lpszMenuName", wintypes.LPCWSTR),
                ("lpszClassName", wintypes.LPCWSTR)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG),
                ("biHeight", wintypes.LONG), ("biPlanes", wintypes.WORD),
                ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
                ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD),
                ("biClrImportant", wintypes.DWORD)]


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [("BlendOp", ctypes.c_ubyte), ("BlendFlags", ctypes.c_ubyte),
                ("SourceConstantAlpha", ctypes.c_ubyte), ("AlphaFormat", ctypes.c_ubyte)]


def _sig(lib, name, restype, *argtypes):
    f = getattr(lib, name)
    f.restype, f.argtypes = restype, argtypes


_P = ctypes.c_void_p
_sig(_u, "GetWindowLongPtrW", ctypes.c_ssize_t, HWND, INT)
_sig(_u, "SetWindowLongPtrW", ctypes.c_ssize_t, HWND, INT, ctypes.c_ssize_t)
_sig(_u, "SetWindowPos", wintypes.BOOL, HWND, HWND, INT, INT, INT, INT, UINT)
_sig(_u, "BeginDeferWindowPos", _P, INT)
_sig(_u, "DeferWindowPos", _P, _P, HWND, HWND, INT, INT, INT, INT, UINT)
_sig(_u, "EndDeferWindowPos", wintypes.BOOL, _P)
_sig(_u, "CreateWindowExW", HWND, wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR,
     wintypes.DWORD, INT, INT, INT, INT, HWND, _P, wintypes.HINSTANCE, _P)
_sig(_u, "DefWindowProcW", LRESULT, HWND, UINT, wintypes.WPARAM, wintypes.LPARAM)
_sig(_u, "LoadCursorW", _P, wintypes.HINSTANCE, _P)
_sig(_u, "SetCursor", _P, _P)
_sig(_u, "UpdateLayeredWindow", wintypes.BOOL, HWND, _P, ctypes.POINTER(wintypes.POINT),
     ctypes.POINTER(wintypes.SIZE), _P, ctypes.POINTER(wintypes.POINT), wintypes.DWORD,
     ctypes.POINTER(BLENDFUNCTION), wintypes.DWORD)
_sig(_u, "GetDC", _P, HWND)
_sig(_u, "ReleaseDC", INT, HWND, _P)
_sig(_u, "PostThreadMessageW", wintypes.BOOL, wintypes.DWORD, UINT, wintypes.WPARAM,
     wintypes.LPARAM)
_sig(_u, "SetTimer", ctypes.c_size_t, HWND, ctypes.c_size_t, UINT, _P)
_sig(_g, "CreateCompatibleDC", _P, _P)
_sig(_g, "DeleteDC", wintypes.BOOL, _P)
_sig(_g, "CreateDIBSection", _P, _P, ctypes.POINTER(BITMAPINFOHEADER), UINT,
     ctypes.POINTER(_P), _P, wintypes.DWORD)
_sig(_g, "SelectObject", _P, _P, _P)
_sig(_g, "DeleteObject", wintypes.BOOL, _P)
_sig(_k, "GetModuleHandleW", wintypes.HMODULE, wintypes.LPCWSTR)

GWL_STYLE, GWLP_HWNDPARENT = -16, -8
WS_CAPTION, WS_THICKFRAME, WS_POPUP = 0x00C00000, 0x00040000, 0x80000000
WS_MINIMIZE, WS_MAXIMIZE = 0x20000000, 0x01000000
WS_EX_LAYERED, WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x80000, 0x80, 0x08000000
SWP_NOSIZE, SWP_NOMOVE, SWP_NOZORDER, SWP_NOACTIVATE = 0x1, 0x2, 0x4, 0x10
SWP_FRAMECHANGED, SWP_SHOWWINDOW = 0x20, 0x40
SW_SHOWNOACTIVATE, SW_RESTORE = 4, 9
WM_TIMER, WM_SETCURSOR, WM_MOUSEACTIVATE, WM_MOUSEMOVE = 0x113, 0x20, 0x21, 0x200
WM_LBUTTONDOWN, WM_LBUTTONUP, WM_CAPTURECHANGED, WM_APP = 0x201, 0x202, 0x215, 0x8000
MA_NOACTIVATE, IDC_ARROW, IDC_SIZENWSE, IDC_HAND = 3, 32512, 32642, 32649
DWMWA_WINDOW_CORNER_PREFERENCE, DWMWCP_DEFAULT, DWMWCP_DONOTROUND = 33, 0, 1

# The frame's shape, in page pixels (multiplied by the screen's scale)
HEAD, PAD_SIDE, PAD_TOP, PAD_BOTTOM, CUT, GRIP = 28, 4, 3, 14, 16, 18
MIN_W, MIN_H = 260, 180

OWNER = None              # JARVIS's own window (app.py sets it when the window shows)
_docked = {}              # widget id -> everything about one docked app (frames thread only)
_by_frame = {}            # frame window -> widget id
_jobs = queue.Queue()
_thread = None
_thread_id = None
_ready = threading.Event()
_class_name = "JarvisAppFrame"
_wndproc = None           # kept alive: Windows calls it


def set_owner(hwnd):
    global OWNER
    OWNER = hwnd


# ==========================================
# THE FRAMES THREAD
# ==========================================

def _start():
    global _thread
    if _thread and _thread.is_alive():
        return
    _ready.clear()
    _thread = threading.Thread(target=_run, name="app-frames", daemon=True)
    _thread.start()
    _ready.wait(5)


def _run():
    global _thread_id, _wndproc
    _thread_id = _k.GetCurrentThreadId()
    msg = wintypes.MSG()
    _u.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)       # creates our message queue
    _wndproc = WNDPROC(_frame_proc)
    wc = WNDCLASSW(lpfnWndProc=_wndproc, hInstance=_k.GetModuleHandleW(None),
                   hCursor=_u.LoadCursorW(None, IDC_ARROW), lpszClassName=_class_name)
    _u.RegisterClassW(ctypes.byref(wc))
    _u.SetTimer(None, 0, 30, None)                             # keep things lined up
    _ready.set()
    while _u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        if not msg.hWnd and msg.message == WM_APP:
            _drain()
        elif not msg.hWnd and msg.message == WM_TIMER:
            try:
                _tick()
            except Exception:
                log.exception("Couldn't line up the docked apps")
        else:
            _u.TranslateMessage(ctypes.byref(msg))
            _u.DispatchMessageW(ctypes.byref(msg))


def _drain():
    while True:
        try:
            fn, args, box, done = _jobs.get_nowait()
        except queue.Empty:
            return
        try:
            box["result"] = fn(*args)
        except Exception as error:
            box["error"] = error
        done.set()


def _call(fn, *args):
    """Run fn on the frames thread (where every frame lives) and return its result."""
    _start()
    if threading.get_ident() == _thread.ident:
        return fn(*args)
    box, done = {}, threading.Event()
    _jobs.put((fn, args, box, done))
    _u.PostThreadMessageW(_thread_id, WM_APP, 0, 0)
    if not done.wait(5):
        log.warning("The app-frames thread didn't answer in time")
        return None
    if "error" in box:
        raise box["error"]
    return box.get("result")


# ==========================================
# FINDING THE APP'S WINDOW
# ==========================================

def _rect(hwnd):
    r = wintypes.RECT()
    _u.GetWindowRect(hwnd, ctypes.byref(r))
    return (r.left, r.top, r.right - r.left, r.bottom - r.top)


def find_window(words, timeout=15.0):
    """The visible top-level window whose title contains any of these words
    (waiting up to timeout seconds for an app that's still starting)."""
    words = [w.lower() for w in words if w]
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, HWND, wintypes.LPARAM)
    def check(hwnd, _):
        if (hwnd != OWNER and hwnd not in _by_frame and _u.IsWindowVisible(hwnd)
                and not _u.GetWindow(hwnd, 4)):                   # not owned by another
            length = _u.GetWindowTextLengthW(hwnd)
            if length:
                buffer = ctypes.create_unicode_buffer(length + 1)
                _u.GetWindowTextW(hwnd, buffer, length + 1)
                if any(w in buffer.value.lower() for w in words):
                    found.append(hwnd)
        return True

    end = time.time() + timeout
    while True:
        found.clear()
        _u.EnumWindows(check, 0)
        if found or time.time() > end:
            return found[0] if found else None
        time.sleep(0.4)


# ==========================================
# DRAWING THE FRAME
# ==========================================

def _scale():
    try:
        return max(1.0, _u.GetDpiForWindow(OWNER) / 96)
    except Exception:
        return 1.0


def _font(size, bold=True):
    from PIL import ImageFont
    name = "segoeuib.ttf" if bold else "segoeui.ttf"
    try:
        return ImageFont.truetype(os.path.join(os.environ.get("WINDIR", r"C:\Windows"),
                                               "Fonts", name), size)
    except OSError:
        return ImageFont.load_default()


def _close_box(w, s):
    """Where the close button is in the frame: (left, top, right, bottom)."""
    cx, cy, half = w - round(CUT * s) - round(14 * s), round(HEAD * s) / 2, round(11 * s)
    return (cx - half, cy - half, cx + half, cy + half)


def draw_frame(w, h, title, s):
    """The frame as a see-through picture, like the page's widgets."""
    from PIL import Image, ImageDraw
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    cut, head, line = round(CUT * s), round(HEAD * s), max(1, round(s))
    shape = [(0, 0), (w - 1 - cut, 0), (w - 1, cut), (w - 1, h - 1), (cut, h - 1),
             (0, h - 1 - cut)]
    d.polygon(shape, fill=(8, 18, 30, 228))
    d.polygon([(0, 0), (w - 1 - cut, 0), (w - 1, cut), (w - 1, head), (0, head)],
              fill=(14, 32, 52, 240))
    d.line([(0, head), (w - 1, head)], fill=(76, 168, 232, 70), width=1)
    d.line(shape + [shape[0]], fill=(76, 168, 232, 180), width=line)
    # The name tab: cyan, with a slanted end, letters spaced out
    font, text, spacing = _font(round(10.5 * s)), title.upper()[:40], 2 * s
    widths = [d.textlength(c, font=font) for c in text]
    tab_w = round(12 * s + sum(widths) + spacing * max(0, len(text) - 1) + 20 * s)
    tab_h = round(22 * s)
    d.polygon([(line, line), (tab_w, line), (tab_w - round(10 * s), tab_h), (line, tab_h)],
              fill=(76, 168, 232, 240))
    x = 12 * s
    for c, cw in zip(text, widths):
        d.text((x, tab_h / 2 + line), c, font=font, fill=(3, 17, 29, 255), anchor="lm")
        x += cw + spacing
    # Close button and resize corner
    left, top, right, bottom = _close_box(w, s)
    d.text(((left + right) / 2, (top + bottom) / 2), "\u00d7", font=_font(round(17 * s), False),
           fill=(150, 175, 196, 255), anchor="mm")
    for i in range(3):
        o = (4 + i * 4) * s
        d.line([(w - 3 * s - o, h - 3 * s), (w - 3 * s, h - 3 * s - o)],
               fill=(124, 196, 245, 160), width=line)
    return img


def _paint(d, rect):
    """Draw the frame and put it at rect (x, y, w, h) in one step."""
    from PIL import Image, ImageChops
    x, y, w, h = rect
    img = draw_frame(w, h, d["title"], d["s"])
    r, g, b, a = img.split()
    r, g, b = (ImageChops.multiply(c, a) for c in (r, g, b))   # Windows wants this
    data = Image.merge("RGBA", (b, g, r, a)).tobytes()          # blue, green, red, alpha
    header = BITMAPINFOHEADER(biSize=ctypes.sizeof(BITMAPINFOHEADER), biWidth=w,
                              biHeight=-h, biPlanes=1, biBitCount=32)
    screen = _u.GetDC(None)
    memory = _g.CreateCompatibleDC(screen)
    bits = _P()
    bitmap = _g.CreateDIBSection(memory, ctypes.byref(header), 0, ctypes.byref(bits), None, 0)
    try:
        ctypes.memmove(bits, data, len(data))
        old = _g.SelectObject(memory, bitmap)
        blend = BLENDFUNCTION(0, 0, 255, 1)                       # use the picture's alpha
        _u.UpdateLayeredWindow(d["frame"], screen, ctypes.byref(wintypes.POINT(x, y)),
                               ctypes.byref(wintypes.SIZE(w, h)), memory,
                               ctypes.byref(wintypes.POINT(0, 0)), 0, ctypes.byref(blend), 2)
        _g.SelectObject(memory, old)
    finally:
        _g.DeleteObject(bitmap)
        _g.DeleteDC(memory)
        _u.ReleaseDC(None, screen)
    d["drawn"] = (w, h)


# ==========================================
# PLACING FRAME + APP TOGETHER
# ==========================================

def app_box(rect, s):
    """Where the app goes inside a frame at rect (x, y, w, h)."""
    x, y, w, h = rect
    side, top, bottom = round(PAD_SIDE * s), round((HEAD + PAD_TOP) * s), round(PAD_BOTTOM * s)
    return (x + side, y + top, max(1, w - 2 * side), max(1, h - top - bottom))


def frame_size(app_w, app_h, s):
    """How big a frame must be to hold an app of this size (app_box the other way round)."""
    side, top, bottom = round(PAD_SIDE * s), round((HEAD + PAD_TOP) * s), round(PAD_BOTTOM * s)
    return app_w + 2 * side, app_h + top + bottom


def _least(d):
    """The smallest the frame may be: our own limit, or more if the app has a bigger
    minimum size of its own (found out when it refused to shrink further)."""
    s = d["s"]
    least = d.get("least", (0, 0))
    return max(round(MIN_W * s), least[0]), max(round(MIN_H * s), least[1])


def _origin():
    """Top-left of JARVIS's page on screen."""
    origin = wintypes.POINT(0, 0)
    _u.ClientToScreen(OWNER, ctypes.byref(origin))
    return origin.x, origin.y


def _place(d, rect):
    """Move (and if needed resize) the frame and its app together."""
    app = app_box(rect, d["s"])
    flags = SWP_NOACTIVATE | SWP_NOZORDER
    if d.get("drawn") != rect[2:]:
        _paint(d, rect)                                   # new size: redraw + move at once
        _u.SetWindowPos(d["hwnd"], None, *app, flags)
    else:
        batch = _u.BeginDeferWindowPos(2)                 # both move in the same instant
        if batch:
            batch = _u.DeferWindowPos(batch, d["frame"], None, *rect, flags | SWP_NOSIZE)
        if batch:
            batch = _u.DeferWindowPos(batch, d["hwnd"], None, *app, flags)
        if not (batch and _u.EndDeferWindowPos(batch)):
            _u.SetWindowPos(d["frame"], None, *rect, flags | SWP_NOSIZE)
            _u.SetWindowPos(d["hwnd"], None, *app, flags)
    ox, oy = _origin()
    d["rect"], d["app"], d["rel"] = rect, app, (rect[0] - ox, rect[1] - oy, rect[2], rect[3])
    # Some apps won't go below a size of their own (Chrome, Discord...). Then the
    # frame grows to fit the app, so the app never spills out over its border.
    real = _rect(d["hwnd"])
    if real[2] > app[2] or real[3] > app[3]:
        need = frame_size(max(real[2], app[2]), max(real[3], app[3]), d["s"])
        old = d.get("least", (0, 0))
        d["least"] = (max(old[0], need[0] if real[2] > app[2] else 0),
                      max(old[1], need[1] if real[3] > app[3] else 0))
        least_w, least_h = _least(d)
        if rect[2] < least_w or rect[3] < least_h:
            _place(d, (rect[0], rect[1], max(rect[2], least_w), max(rect[3], least_h)))


def _above(first, second):
    """Is window first stacked above window second?"""
    window = _u.GetWindow(second, 3)                  # GW_HWNDPREV: the next one up
    for _ in range(500):
        if not window:
            return False
        if window == first:
            return True
        window = _u.GetWindow(window, 3)
    return False


def _tick():
    """Every 30 ms: follow JARVIS's window, put back apps that moved themselves, and
    close the widget of an app that was closed."""
    from . import widgets
    if not _docked or not OWNER:
        return
    ox, oy = _origin()
    gone = []
    for widget_id, d in _docked.items():
        if not _u.IsWindow(d["hwnd"]):
            gone.append(widget_id)
            continue
        if d.get("drag"):
            continue
        if _u.IsZoomed(d["hwnd"]) or _u.IsIconic(d["hwnd"]):   # e.g. double-clicked its tabs
            _u.ShowWindow(d["hwnd"], SW_RESTORE)
            d["app"] = None
        if _above(d["frame"], d["hwnd"]):
            _keep_under(d)
        rx, ry, w, h = d["rel"]
        rect = (ox + rx, oy + ry, w, h)
        if rect != d["rect"] or _rect(d["hwnd"]) != d["app"]:
            _place(d, rect)
    for widget_id in gone:
        widgets.close(widget_id)


# ==========================================
# THE FRAME'S MOUSE HANDLING
# ==========================================

def _cursor():
    p = wintypes.POINT()
    _u.GetCursorPos(ctypes.byref(p))
    return p.x, p.y


def _zone(d, x, y):
    """What's under the mouse at frame point x, y."""
    w, h = d["rect"][2:]
    s = d["s"]
    left, top, right, bottom = _close_box(w, s)
    if left <= x <= right and top <= y <= bottom:
        return "close"
    if x >= w - GRIP * s and y >= h - GRIP * s:
        return "resize"
    return "move"


def _frame_proc(hwnd, message, wparam, lparam):
    try:
        widget_id = _by_frame.get(hwnd)
        d = _docked.get(widget_id)
        if d is not None:
            result = _frame_message(widget_id, d, message, lparam)
            if result is not None:
                return result
    except Exception:
        log.exception("App frame message failed")
    return _u.DefWindowProcW(hwnd, message, wparam, lparam)


def _frame_message(widget_id, d, message, lparam):
    from . import widgets
    if message == WM_MOUSEACTIVATE:
        return MA_NOACTIVATE                          # clicking the frame never steals focus
    if message == WM_SETCURSOR:
        cx, cy = _cursor()
        zone = _zone(d, cx - d["rect"][0], cy - d["rect"][1])
        cursor = {"resize": IDC_SIZENWSE, "close": IDC_HAND}.get(zone, IDC_ARROW)
        _u.SetCursor(_u.LoadCursorW(None, cursor))
        return 1
    if message == WM_LBUTTONDOWN:
        x, y = ctypes.c_short(lparam & 0xFFFF).value, ctypes.c_short(lparam >> 16 & 0xFFFF).value
        zone = _zone(d, x, y)
        if zone == "close":
            widgets.close(widget_id)
            return 0
        _u.SetForegroundWindow(d["hwnd"])             # clicking the frame = using the app
        d["drag"] = {"mode": zone, "cursor": _cursor(), "rect": d["rect"]}
        _u.SetCapture(d["frame"])
        return 0
    if message == WM_MOUSEMOVE and d.get("drag"):
        _drag_to(widget_id, d, _cursor())
        return 0
    if message in (WM_LBUTTONUP, WM_CAPTURECHANGED) and d.get("drag"):
        drag, d["drag"] = d["drag"], None
        if message == WM_LBUTTONUP:
            _u.ReleaseCapture()
        if drag.get("spot"):                          # let go at an edge: fill that half
            _place(d, _offset(drag["spot"]))
        _show_preview(None)
        _save_spot(widget_id, d["rel"])
        _report(widget_id, d)
        return 0
    return None


def _client():
    client = wintypes.RECT()
    _u.GetClientRect(OWNER, ctypes.byref(client))
    return client.right, client.bottom


def _offset(rel):
    """A box relative to JARVIS's page, as a box on the screen."""
    ox, oy = _origin()
    return (ox + rel[0], oy + rel[1], rel[2], rel[3])


def _others(widget_id, s):
    """Every other widget's box (page ones and app ones), relative to the page, in
    screen pixels."""
    from . import widgets
    found = [[round(v * s) for v in box] for box in widgets.boxes("page").values()]
    return found + [list(o["rel"]) for i, o in _docked.items() if i != widget_id and o.get("rel")]


def _drag_to(widget_id, d, cursor):
    """Follow the mouse while a frame is dragged or resized, sticking to nearby
    edges, and showing where it'll go when it's dragged to the window's edge."""
    from . import widgets
    drag, s = d["drag"], d["s"]
    dx, dy = cursor[0] - drag["cursor"][0], cursor[1] - drag["cursor"][1]
    ox, oy = _origin()
    x, y, w, h = drag["rect"]
    cw, ch = _client()
    free = widgets.area(cw, ch, s)
    others = _others(widget_id, s)
    if drag["mode"] == "move":
        rel = widgets.snap_move((x + dx - ox, y + dy - oy, w, h), others, free, s)
        spot = widgets.edge_spot(cursor[0] - ox, cursor[1] - oy, cw, ch, s)
        drag["spot"] = widgets.spot_box(widgets.SPOTS[spot], free, s) if spot else None
        _show_preview(drag["spot"] and [v / s for v in drag["spot"]])
    else:
        least_w, least_h = _least(d)
        rel = widgets.snap_resize((x - ox, y - oy, max(least_w, w + dx), max(least_h, h + dy)),
                                  others, free, s, least_w / s, least_h / s)
    rect = _offset(rel)
    if rect != d["rect"]:
        _place(d, rect)


def _show_preview(box):
    """The glowing outline on the page that shows where a widget will snap to."""
    from . import face
    face._send("widget", {"action": "preview", "box": box})


def _report(widget_id, d):
    from . import widgets
    widgets.set_box(widget_id, [v / d["s"] for v in d["rel"]])


def place(widget_id, box):
    """Move and resize an app widget to box (x, y, w, h in page pixels)."""
    if widget_id not in _docked:
        return "That app widget isn't open."
    _call(_place_box, widget_id, box)
    return None


def _place_box(widget_id, box):
    d = _docked.get(widget_id)
    if not d:
        return
    s = d["s"]
    rel = [round(v * s) for v in box]
    least_w, least_h = _least(d)
    rel[2], rel[3] = max(least_w, rel[2]), max(least_h, rel[3])
    _place(d, _offset(rel))
    _keep_under(d)
    _save_spot(widget_id, d["rel"])
    _report(widget_id, d)


# ==========================================
# REMEMBERING WHERE EACH APP WIDGET WAS
# ==========================================

def _spots_file():
    from . import profile
    return profile.data_file("app_widgets.json")


def _load_spot(widget_id):
    try:
        with open(_spots_file(), encoding="utf-8") as f:
            spot = json.load(f).get(widget_id)
        return tuple(int(v) for v in spot) if spot and len(spot) == 4 else None
    except (OSError, ValueError, TypeError):
        return None


def _save_spot(widget_id, rel):
    try:
        try:
            with open(_spots_file(), encoding="utf-8") as f:
                spots = json.load(f)
        except (OSError, ValueError):
            spots = {}
        spots[widget_id] = list(rel)
        with open(_spots_file(), "w", encoding="utf-8") as f:
            json.dump(spots, f)
    except OSError:
        pass


def _first_spot(widget_id, s):
    """Where a new app widget goes: where it was last time, else the middle of
    JARVIS's window (a little lower and to the right for each one already open)."""
    client = wintypes.RECT()
    _u.GetClientRect(OWNER, ctypes.byref(client))
    cw, ch = client.right, client.bottom
    spot = _load_spot(widget_id)
    if spot:
        rx, ry, w, h = spot
    else:
        w, h = max(round(MIN_W * s), int(cw * 0.62)), max(round(MIN_H * s), int(ch * 0.7))
        step = round(28 * s) * len(_docked)
        rx, ry = (cw - w) // 2 + step, int(ch * 0.1) + step
    w, h = min(w, max(round(MIN_W * s), cw)), min(h, max(round(MIN_H * s), ch))
    rx = max(0, min(rx, cw - w))
    ry = max(0, min(ry, ch - h))
    return rx, ry, w, h


# ==========================================
# DOCKING AND UNDOCKING
# ==========================================

def dock(widget_id, hwnd, title):
    """Put the app in a frame of JARVIS's. Returns a problem to report, or None."""
    if not OWNER:
        return "Apps can only be shown in widgets in JARVIS's own window."
    return _call(_dock, widget_id, hwnd, title)


def _dock(widget_id, hwnd, title):
    if widget_id in _docked:
        return None
    if any(d["hwnd"] == hwnd for d in _docked.values()):
        return "That app is already in another widget."
    if _u.IsIconic(hwnd) or _u.IsZoomed(hwnd):
        _u.ShowWindow(hwnd, SW_RESTORE)
    s = _scale()
    # The frame's title leaves out the app's name, so looking for "Chrome" by
    # title (desktop.py) finds the app itself, never its frame
    frame = _u.CreateWindowExW(WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE,
                               _class_name, "JARVIS widget frame", WS_POPUP,
                               0, 0, 10, 10, OWNER, None, _k.GetModuleHandleW(None), None)
    if not frame:
        return "I couldn't make a frame for it."
    style = _u.GetWindowLongPtrW(hwnd, GWL_STYLE)
    d = {"hwnd": hwnd, "frame": frame, "title": title, "s": s, "style": style,
         "old_rect": _rect(hwnd), "rect": None, "app": None, "drag": None}
    _docked[widget_id] = d
    _by_frame[frame] = widget_id
    _u.SetWindowLongPtrW(hwnd, GWL_STYLE, style & ~(WS_CAPTION | WS_THICKFRAME))
    corner = ctypes.c_int(DWMWCP_DONOTROUND)                  # square, like the frame
    _dwm.DwmSetWindowAttribute(hwnd, DWMWA_WINDOW_CORNER_PREFERENCE,
                               ctypes.byref(corner), ctypes.sizeof(corner))
    _u.SetWindowLongPtrW(hwnd, GWLP_HWNDPARENT, frame)        # the app stays above its frame
    rx, ry, w, h = _first_spot(widget_id, s)
    ox, oy = _origin()
    _place(d, (ox + rx, oy + ry, w, h))
    _u.ShowWindow(frame, SW_SHOWNOACTIVATE)
    _u.SetWindowPos(hwnd, None, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER |
                    SWP_NOACTIVATE | SWP_FRAMECHANGED | SWP_SHOWWINDOW)
    _keep_under(d)
    _report(widget_id, d)
    return None


def _keep_under(d):
    """Put the frame directly beneath its app (the app must never be hidden by it)."""
    _u.SetWindowPos(d["frame"], d["hwnd"], 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)


def undock(widget_id):
    """Give the app its frame and old place back (it keeps running)."""
    if _thread and _thread.is_alive():
        _call(_undock, widget_id)


def _undock(widget_id):
    d = _docked.pop(widget_id, None)
    if not d:
        return
    _by_frame.pop(d["frame"], None)
    if d.get("rel"):
        _save_spot(widget_id, d["rel"])
    hwnd = d["hwnd"]
    if _u.IsWindow(hwnd):
        _u.SetWindowLongPtrW(hwnd, GWLP_HWNDPARENT, 0)
        _u.SetWindowLongPtrW(hwnd, GWL_STYLE, d["style"] & ~(WS_MINIMIZE | WS_MAXIMIZE))
        corner = ctypes.c_int(DWMWCP_DEFAULT)
        _dwm.DwmSetWindowAttribute(hwnd, DWMWA_WINDOW_CORNER_PREFERENCE,
                                   ctypes.byref(corner), ctypes.sizeof(corner))
        _u.SetWindowPos(hwnd, None, *d["old_rect"], SWP_NOACTIVATE | SWP_NOZORDER |
                        SWP_FRAMECHANGED | SWP_SHOWWINDOW)
    _u.DestroyWindow(d["frame"])


def undock_all():
    if _thread and _thread.is_alive():
        _call(lambda: [_undock(i) for i in list(_docked)])


def docked_ids():
    return list(_docked)
