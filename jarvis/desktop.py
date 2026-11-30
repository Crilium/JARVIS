"""
JARVIS app control: work apps like a person would, but IN THE BACKGROUND, without
taking over your real mouse pointer or keyboard.

How it works:
  - Buttons, menus, tabs, links and text boxes are used through Windows UI
    Automation (the accessibility system screen readers use). JARVIS "presses" a
    button or fills a text box directly, so your pointer never moves.
  - For things without names (common in Discord, Spotify, games, web pages) he
    takes a picture of just that window (even if it's covered by others), has the
    AI find the target, and sends the click straight to that window.
  - Some apps ignore background clicks or keys. When that happens JARVIS tells
    you. With the "real_mouse" setting on "ask" (default) he asks to borrow the
    real mouse/keyboard for those cases, then puts your pointer and window back.

Safety: anything that looks like sending, buying, deleting or posting asks you
first (RISKY_WORDS), and pressing Enter in a chat or email app asks first.
"""

import ctypes
import json
import re
import time
from ctypes import wintypes

# Borrowing the REAL mouse/keyboard, for things background control can't do
# (hover-only controls like video players, keyboard shortcuts, stubborn apps):
#   "off" = never   "ask" = ask you first, once per request   "on" = whenever needed
REAL_MOUSE = "ask"

# Per-request state (main.py calls start_request / end_request around each request)
_borrowed = False          # we've taken the real mouse during this request
_permission = None         # the answer to "may I borrow your mouse?" this request
_saved_pointer = None
_saved_window = None


def start_request():
    """Remember where the user's pointer and active window are BEFORE anything happens."""
    global _borrowed, _permission, _saved_pointer, _saved_window
    point = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(point))
    _borrowed, _permission = False, None
    _saved_pointer, _saved_window = (point.x, point.y), user32.GetForegroundWindow()


def end_request():
    """Give the pointer and the user's window back after borrowing them."""
    global _borrowed, _permission
    if _borrowed:
        time.sleep(0.3)
        if _saved_pointer:
            user32.SetCursorPos(*_saved_pointer)
        if _saved_window:
            from . import tools
            tools.give_focus_back(_saved_window)
    _borrowed, _permission = False, None


def real_active():
    return _borrowed


def _may_borrow(why):
    """True if we may use the real mouse/keyboard now (asking the user if needed)."""
    global _permission, _borrowed, _saved_pointer, _saved_window
    if REAL_MOUSE == "off":
        return False
    if REAL_MOUSE == "ask" and _permission is None:
        _permission = CONFIRM(f"May I borrow your mouse for a moment, sir? {why}")
    if REAL_MOUSE == "ask" and not _permission:
        return False
    if _saved_pointer is None:          # start_request wasn't called (e.g. a direct test)
        start_request()
    _borrowed = True
    return True


def _wake():
    """Nudge the real pointer so hover-only controls (video players) show up again.
    YouTube hides its player controls ~2 seconds after the pointer stops moving."""
    if not _borrowed:
        return
    point = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(point))
    for dx in (3, -3, 0):
        user32.SetCursorPos(point.x + dx, point.y)
        time.sleep(0.08)
    time.sleep(0.35)

RISKY_WORDS = re.compile(
    r"\b(send|post|publish|tweet|buy|purchase|pay|payment|checkout|check out|order|"
    r"delete|remove|uninstall|erase|wipe|format|submit|transfer|withdraw|"
    r"unsubscribe|reply all|sign out|log out|discard)\b", re.I)
CHAT_APPS = re.compile(r"discord|teams|slack|outlook|gmail|mail|whatsapp|messenger|"
                       r"telegram|signal|skype|instagram|reddit|twitter|x\.com", re.I)

CONFIRM = lambda question: False   # noqa: E731  set by tools.py

user32 = ctypes.windll.user32
_last_window = None                # the window JARVIS last worked in


# ==========================================
# FINDING WINDOWS AND CONTROLS
# ==========================================

def _window(name=None):
    """The target window: by (part of) its title, else the last one used,
    else whatever is in front."""
    import uiautomation as auto

    global _last_window
    if name:
        wanted = name.lower().strip()
        windows = [w for w in auto.GetRootControl().GetChildren() if (w.Name or "").strip()]
        exact = [w for w in windows if w.Name.lower() == wanted]
        partial = [w for w in windows if wanted in w.Name.lower()]
        found = (exact or partial or [None])[0]
        if found is None:
            raise LookupError(f"no open window matches '{name}'. It may need opening first")
        _last_window = found
    elif _last_window is None or not _last_window.Exists(0, 0):
        _last_window = auto.GetForegroundControl().GetTopLevelControl()
    # A minimised window can't be seen or clicked: restore it WITHOUT focusing it
    hwnd = _last_window.NativeWindowHandle
    if hwnd and user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 4)    # SW_SHOWNOACTIVATE
        time.sleep(0.4)
    return _last_window


_INTERACTIVE = {"ButtonControl", "MenuItemControl", "HyperlinkControl", "EditControl",
                "TabItemControl", "ListItemControl", "CheckBoxControl", "RadioButtonControl",
                "ComboBoxControl", "TreeItemControl", "SplitButtonControl", "DocumentControl"}


def _controls(window, limit=400):
    import uiautomation as auto

    found = []
    for control, _depth in auto.WalkControl(window, maxDepth=25):
        if control.ControlTypeName in _INTERACTIVE and (control.Name or "").strip():
            found.append(control)
            if len(found) >= limit:
                break
    return found


def _clean_name(name):
    """Accept 'One', '"One"', 'Button: One', '"One" (button)'."""
    name = re.sub(r"^\s*\w+\s*:\s*", "", name)
    return re.sub(r"\s*\(\w+\)\s*$", "", name).strip(" '\"").lower()


def _match(controls, name):
    wanted = _clean_name(name)
    exact = [c for c in controls if c.Name.strip().lower() == wanted]
    return exact or [c for c in controls if wanted in c.Name.lower()]


# ==========================================
# BACKGROUND INPUT (no real mouse/keyboard)
# ==========================================

def _press_in_background(control):
    """Activate a control the way a screen reader would. True if it worked."""
    attempts = (
        ("GetInvokePattern", lambda p: p.Invoke()),
        ("GetTogglePattern", lambda p: p.Toggle()),
        ("GetSelectionItemPattern", lambda p: p.Select()),
        ("GetExpandCollapsePattern", lambda p: p.Expand() if p.ExpandCollapseState == 0
                                               else p.Collapse()),
        ("GetLegacyIAccessiblePattern", lambda p: p.DoDefaultAction()),
    )
    for getter, action in attempts:
        try:
            pattern = getattr(control, getter)()
            if pattern:
                action(pattern)
                return True
        except Exception:
            continue
    return False


def _deepest_child(top, sx, sy):
    """The innermost child window under a screen point, plus the point in its coordinates."""
    hwnd = top
    while True:
        pt = wintypes.POINT(sx, sy)
        user32.ScreenToClient(hwnd, ctypes.byref(pt))
        child = user32.ChildWindowFromPointEx(hwnd, pt, 0x0007)   # skip invisible/disabled/transparent
        if not child or child == hwnd:
            return hwnd, pt.x, pt.y
        hwnd = child


def _post_click(top_hwnd, sx, sy, button="left"):
    """Send a click straight to a window at a screen point. The real pointer stays put."""
    hwnd, x, y = _deepest_child(top_hwnd, int(sx), int(sy))
    lparam = (y & 0xFFFF) << 16 | (x & 0xFFFF)
    down, up, flag = (0x0204, 0x0205, 0x0002) if button == "right" else (0x0201, 0x0202, 0x0001)
    user32.PostMessageW(hwnd, 0x0200, 0, lparam)                    # WM_MOUSEMOVE
    for _ in range(2 if button == "double" else 1):
        user32.PostMessageW(hwnd, down, flag, lparam)
        time.sleep(0.04)
        user32.PostMessageW(hwnd, up, 0, lparam)
        time.sleep(0.04)


def _capture(hwnd):
    """Picture of one window, even if other windows cover it. Returns (image, rect)."""
    import win32gui
    import win32ui
    from PIL import Image, ImageGrab

    left, top, right, bottom = win32gui.GetWindowRect(hwnd)
    if _borrowed and user32.GetForegroundWindow() == hwnd:
        # The window is in front (we borrowed the mouse): a normal screenshot also
        # captures video and hover effects, which the background method can't.
        _wake()
        return ImageGrab.grab(bbox=(left, top, right, bottom), all_screens=True).convert("RGB"), \
            (left, top, right, bottom)
    width, height = right - left, bottom - top
    window_dc = win32gui.GetWindowDC(hwnd)
    mfc_dc = win32ui.CreateDCFromHandle(window_dc)
    save_dc = mfc_dc.CreateCompatibleDC()
    bitmap = win32ui.CreateBitmap()
    bitmap.CreateCompatibleBitmap(mfc_dc, width, height)
    save_dc.SelectObject(bitmap)
    user32.PrintWindow(hwnd, save_dc.GetSafeHdc(), 2)                # PW_RENDERFULLCONTENT
    image = Image.frombuffer("RGB", (width, height), bitmap.GetBitmapBits(True),
                             "raw", "BGRX", 0, 1)
    win32gui.DeleteObject(bitmap.GetHandle())
    save_dc.DeleteDC()
    mfc_dc.DeleteDC()
    win32gui.ReleaseDC(hwnd, window_dc)
    return image, (left, top, right, bottom)


class _GUITHREADINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("flags", wintypes.DWORD),
                ("hwndActive", wintypes.HWND), ("hwndFocus", wintypes.HWND),
                ("hwndCapture", wintypes.HWND), ("hwndMenuOwner", wintypes.HWND),
                ("hwndMoveSize", wintypes.HWND), ("hwndCaret", wintypes.HWND),
                ("rcCaret", wintypes.RECT)]


def _focus_hwnd(top_hwnd):
    """The control inside a window that has keyboard focus (where typing goes)."""
    info = _GUITHREADINFO(cbSize=ctypes.sizeof(_GUITHREADINFO))
    thread = user32.GetWindowThreadProcessId(top_hwnd, None)
    if user32.GetGUIThreadInfo(thread, ctypes.byref(info)) and info.hwndFocus:
        return info.hwndFocus
    return top_hwnd


def _bg_type(top_hwnd, text):
    """Type text into a window's focused box by sending it characters (no keyboard)."""
    target = _focus_hwnd(top_hwnd)
    for char in text:
        if char == "\n":
            _bg_key(top_hwnd, "enter")
            continue
        user32.PostMessageW(target, 0x0102, ord(char), 1)        # WM_CHAR
        time.sleep(0.004)


def _bg_key(top_hwnd, key):
    """Press a single key (enter, esc, tab, arrows, delete...) in a window, in the background."""
    vk = _vk_for(key)
    target = _focus_hwnd(top_hwnd)
    scan = user32.MapVirtualKeyW(vk, 0)
    user32.PostMessageW(target, 0x0100, vk, 1 | (scan << 16))             # WM_KEYDOWN
    if vk in (0x0D, 0x09, 0x1B, 0x08):                                    # these also send a char
        user32.PostMessageW(target, 0x0102, vk, 1 | (scan << 16))
    user32.PostMessageW(target, 0x0101, vk, 1 | (scan << 16) | 0xC0000000)  # WM_KEYUP


def _post_drag(top_hwnd, x1, y1, x2, y2, steps=12):
    """Drag inside a window with messages (no real mouse). Not every app accepts this."""
    hwnd, cx1, cy1 = _deepest_child(top_hwnd, int(x1), int(y1))
    point = wintypes.POINT(int(x2), int(y2))
    user32.ScreenToClient(hwnd, ctypes.byref(point))
    def lp(x, y):
        return (int(y) & 0xFFFF) << 16 | (int(x) & 0xFFFF)
    user32.PostMessageW(hwnd, 0x0200, 0, lp(cx1, cy1))
    user32.PostMessageW(hwnd, 0x0201, 0x0001, lp(cx1, cy1))             # LBUTTONDOWN
    for i in range(1, steps + 1):
        x = cx1 + (point.x - cx1) * i / steps
        y = cy1 + (point.y - cy1) * i / steps
        user32.PostMessageW(hwnd, 0x0200, 0x0001, lp(x, y))              # MOUSEMOVE, button held
        time.sleep(0.02)
    user32.PostMessageW(hwnd, 0x0202, 0, lp(point.x, point.y))           # LBUTTONUP


def _real_drag(x1, y1, x2, y2, steps=20):
    user32.SetCursorPos(int(x1), int(y1))
    time.sleep(0.08)
    user32.mouse_event(0x02, 0, 0, 0, 0)
    for i in range(1, steps + 1):
        user32.SetCursorPos(int(x1 + (x2 - x1) * i / steps), int(y1 + (y2 - y1) * i / steps))
        time.sleep(0.015)
    time.sleep(0.05)
    user32.mouse_event(0x04, 0, 0, 0, 0)


def _real_type(text):
    """Type with the real keyboard (unicode, any character)."""
    class KI(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    class U(ctypes.Union):
        _fields_ = [("ki", KI), ("pad", ctypes.c_byte * 32)]

    class INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("u", U)]

    for char in text:
        if char == "\n":
            _real_keys(["enter"])
            continue
        down = INPUT(1, U(ki=KI(0, ord(char), 0x0004, 0, 0)))
        up = INPUT(1, U(ki=KI(0, ord(char), 0x0004 | 0x0002, 0, 0)))
        user32.SendInput(2, (INPUT * 2)(down, up), ctypes.sizeof(INPUT))
        time.sleep(0.005)


# ==========================================
# REAL INPUT (only after _may_borrow says yes)
# ==========================================

def _real_click(x, y, button="left"):
    user32.SetCursorPos(int(x), int(y))
    time.sleep(0.05)
    down, up = (0x08, 0x10) if button == "right" else (0x02, 0x04)
    for _ in range(2 if button == "double" else 1):
        user32.mouse_event(down, 0, 0, 0, 0)
        user32.mouse_event(up, 0, 0, 0, 0)
        time.sleep(0.05)


_VK = {
    "ctrl": 0x11, "control": 0x11, "shift": 0x10, "alt": 0x12, "win": 0x5B, "windows": 0x5B,
    "enter": 0x0D, "return": 0x0D, "tab": 0x09, "esc": 0x1B, "escape": 0x1B,
    "space": 0x20, "backspace": 0x08, "delete": 0x2E, "del": 0x2E, "home": 0x24,
    "end": 0x23, "pageup": 0x21, "pagedown": 0x22, "up": 0x26, "down": 0x28,
    "left": 0x25, "right": 0x27, **{f"f{i}": 0x6F + i for i in range(1, 13)},
}


def _vk_for(name):
    name = name.lower().strip()
    if name in _VK:
        return _VK[name]
    if len(name) == 1:
        return user32.VkKeyScanW(ord(name)) & 0xFF
    raise ValueError(f"unknown key '{name}'")


def _real_keys(parts):
    codes = [_vk_for(p) for p in parts]
    for c in codes:
        user32.keybd_event(c, 0, 0, 0)
    time.sleep(0.03)
    for c in reversed(codes):
        user32.keybd_event(c, 0, 2, 0)


def _bring_to_front(window):
    try:
        window.SetActive()
        window.SetFocus()
    except Exception:
        pass
    time.sleep(0.3)


# ==========================================
# TOOLS
# ==========================================

def _target(window):
    try:
        return _window(window), None
    except LookupError as error:
        return None, f"Error: {error}."


def list_controls(window=None):
    """Names of the buttons, menus, links, tabs and text boxes in a window."""
    win, error = _target(window)
    if error:
        return error
    found = _controls(win)
    if not found:
        return (f"'{win.Name[:50]}' doesn't expose named controls (common in web-based "
                f"apps). Use click_by_sight to click things by how they look instead.")
    seen, lines = set(), []
    for c in found:
        label = f"\"{c.Name.strip()[:60]}\" ({c.ControlTypeName.removesuffix('Control').lower()})"
        if label not in seen:
            seen.add(label)
            lines.append(label)
        if len(lines) >= 70:
            break
    return (f"Controls in '{win.Name[:50]}' (pass just the quoted name to click_control): "
            + "; ".join(lines))


def click_control(name, window=None):
    """Press a button/menu item/link/tab/checkbox by name, in the background."""
    win, error = _target(window)
    if error:
        return error
    matches = _match(_controls(win), name)
    if not matches:
        return (f"Error: no control named '{name}' in '{win.Name[:50]}'. Use list_controls "
                f"to see the names, or click_by_sight to click it by how it looks.")
    target = matches[0]
    label = target.Name.strip()[:60]
    if RISKY_WORDS.search(label) and not CONFIRM(f"Click '{label}' in {win.Name[:40]}, sir?"):
        return "Cancelled by the user at the confirmation prompt; nothing was clicked."
    if _press_in_background(target):
        time.sleep(0.3)
        return f"Clicked '{label}' in '{win.Name[:50]}'."
    rect = target.BoundingRectangle
    if rect.width() > 0:
        _post_click(win.NativeWindowHandle, rect.xcenter(), rect.ycenter())
        time.sleep(0.3)
        return f"Clicked '{label}' in '{win.Name[:50]}' (background click)."
    return f"Error: '{label}' can't be clicked in the background."


def set_text(text, box=None, window=None, append=False, press_enter=False):
    """Fill in a text box without using the keyboard."""
    win, error = _target(window)
    if error:
        return error
    boxes = [c for c in _controls(win) if c.ControlTypeName in ("EditControl", "DocumentControl",
                                                                 "ComboBoxControl")]
    if not boxes:   # unnamed boxes don't show up in _controls; look for any edit box
        import uiautomation as auto
        boxes = [c for c, _ in auto.WalkControl(win, maxDepth=25)
                 if c.ControlTypeName in ("EditControl", "DocumentControl")]
    if box:
        boxes = _match(boxes, box) or boxes
    for candidate in boxes:
        try:
            value = candidate.GetValuePattern()
            if value is None:
                continue
            if press_enter and CHAT_APPS.search(win.Name or "") and not CONFIRM(
                    f"Send \"{text[:80]}\" in {win.Name[:40]}, sir?"):
                return "Cancelled by the user at the confirmation prompt; nothing was typed."
            value.SetValue((value.Value or "") + text if append else text)
            result = f"Entered text into '{(candidate.Name or 'the text box')[:40]}' in '{win.Name[:50]}'."
            if press_enter:
                result += " " + _enter(win, candidate)
            return result
        except Exception:
            continue
    return (f"Error: couldn't find a text box to fill in '{win.Name[:50]}'. Try click_by_sight "
            f"on the box first.")


def _enter(win, control):
    """Press Enter for a text box: background first, real keyboard if allowed."""
    hwnd = control.NativeWindowHandle or win.NativeWindowHandle
    user32.PostMessageW(hwnd, 0x0100, 0x0D, 0x001C0001)    # WM_KEYDOWN Enter
    user32.PostMessageW(hwnd, 0x0102, 0x0D, 0x001C0001)    # WM_CHAR
    user32.PostMessageW(hwnd, 0x0101, 0x0D, 0xC01C0001)    # WM_KEYUP
    return "Sent Enter (some apps ignore background key presses; check if unsure)."


def use_menu(path, window=None):
    """Open menus in order, e.g. 'File > Save As', instead of keyboard shortcuts."""
    steps = [s.strip() for s in re.split(r">|/|->", path) if s.strip()]
    result = ""
    for step in steps:
        result = click_control(step, window)
        if result.startswith(("Error", "Cancelled")):
            return result
        time.sleep(0.4)
        window = None   # stay in the same window
    return f"Used menu: {' > '.join(steps)}."


_LOCATE_SYSTEM = (
    "You locate things in a screenshot of one app window so a program can click them. "
    "Reply with ONLY a JSON object: {\"found\": true, \"x\": <int>, \"y\": <int>, \"what\": "
    "\"<short description of what is at that point>\"} using pixel coordinates in the image "
    "you were given, pointing at the CENTRE of the target. If it isn't visible, reply "
    "{\"found\": false, \"what\": \"<why>\"}. No other text.")


def _locate(win, target):
    """Find a target in a window by sight. Returns (x, y, what) on screen, or an error string."""
    import base64
    import io

    from . import cloud
    from . import tools

    image, (left, top, _r, _b) = _capture(win.NativeWindowHandle)
    scale = min(1.0, 1366 / image.width)
    small = image.resize((max(1, round(image.width * scale)), max(1, round(image.height * scale))))
    buffer = io.BytesIO()
    small.save(buffer, format="PNG")
    picture = base64.b64encode(buffer.getvalue()).decode()

    prompt = f"Window: {win.Name}\nFind: {target}"
    if cloud.available():
        try:
            answer = cloud.look([picture], prompt, _LOCATE_SYSTEM, media_type="image/png")
        except cloud.CloudError as err:
            return f"Error: couldn't look at the window: {err}"
    else:
        answer = tools._look_local([picture], prompt + "\n" + _LOCATE_SYSTEM)
    match = re.search(r"\{.*\}", answer, re.S)
    try:
        spot = json.loads(match.group(0)) if match else {}
    except ValueError:
        spot = {}
    if not spot.get("found") or "x" not in spot:
        return f"Error: couldn't find '{target}' in '{win.Name[:40]}' ({spot.get('what', answer[:100])})."
    what = str(spot.get("what", target))
    if not cloud.available():
        what += " (located by the local model, may be imprecise)"
    return left + int(spot["x"]) / scale, top + int(spot["y"]) / scale, what


def click_by_sight(target, window=None, button="left"):
    """Find something in a window by how it looks and click it (in the background,
    or with the real mouse if it was borrowed for this request)."""
    win, error = _target(window)
    if error:
        return error
    spot = _locate(win, target)
    if isinstance(spot, str):
        return spot
    sx, sy, what = spot
    if (RISKY_WORDS.search(what) or RISKY_WORDS.search(target)) and not CONFIRM(
            f"Click '{what[:50]}' in {win.Name[:40]}, sir?"):
        return "Cancelled by the user at the confirmation prompt; nothing was clicked."
    if _borrowed:
        _bring_to_front(win)
        user32.SetCursorPos(int(sx) - 4, int(sy))   # arrive with a little movement so
        time.sleep(0.1)                             # hover-only controls wake up first
        _wake()
        _real_click(sx, sy, button)
        how = "with the real mouse"
    else:
        _post_click(win.NativeWindowHandle, sx, sy, button)
        how = "in the background; some apps ignore background clicks, check if unsure"
    time.sleep(0.5)
    return f"Clicked {what} in '{win.Name[:40]}' ({how})."


def hover_by_sight(target, window=None):
    """Put the REAL pointer over something, for controls that only appear on hover
    (video player controls, tooltips, hidden menus). Asks to borrow the mouse."""
    win, error = _target(window)
    if error:
        return error
    if not _may_borrow("Some controls only appear when the pointer is over them."):
        return ("Error: hovering needs the real mouse, and that isn't allowed right now "
                "(the user said no, or the real_mouse setting is off).")
    _bring_to_front(win)
    spot = _locate(win, target)
    if isinstance(spot, str):
        return spot
    sx, sy, what = spot
    for dx in (-6, 0):                       # a small movement so pages notice the pointer
        user32.SetCursorPos(int(sx + dx), int(sy))
        time.sleep(0.15)
    time.sleep(0.8)
    return (f"The pointer is over {what}. Any hover controls should now be showing; use "
            f"look_at_window to find them, then click_by_sight (it will use the real mouse).")


def look_at_window(question, window=None):
    """Look at one app window (even if it's behind others) and answer a question."""
    import base64
    import io

    from . import cloud
    from . import tools

    win, error = _target(window)
    if error:
        return error
    image, _rect = _capture(win.NativeWindowHandle)
    image.thumbnail((tools.VISION_MAX_SIZE, tools.VISION_MAX_SIZE))
    buffer = io.BytesIO()
    image.convert("RGB").save(buffer, format="JPEG", quality=85)
    picture = base64.b64encode(buffer.getvalue()).decode()
    prompt = f"This is a screenshot of the '{win.Name}' window.\nQuestion: {question}"
    if tools.CLOUD_EYES and cloud.available():
        try:
            return f"In '{win.Name[:40]}': " + cloud.look([picture], prompt, tools._VISION_SYSTEM)
        except cloud.CloudError:
            pass
    return f"In '{win.Name[:40]}': " + tools._look_local([picture], prompt)


def press_keys(keys, window=None):
    """Keyboard shortcuts need the real keyboard, so only when allowed."""
    parts = [p for p in re.split(r"\s*\+\s*", keys.strip()) if p]
    if not _may_borrow(f"I need to press {keys} on your keyboard."):
        return ("Error: keyboard shortcuts need the real keyboard, which isn't allowed right "
                "now. Use the app's menus instead (use_menu, e.g. 'File > Save').")
    win, error = _target(window)
    if error:
        return error
    if [p.lower() for p in parts] in (["enter"], ["return"]) and CHAT_APPS.search(win.Name or "") \
            and not CONFIRM(f"Press Enter in {win.Name[:40]}? That may send a message, sir."):
        return "Cancelled by the user at the confirmation prompt."
    _bring_to_front(win)
    try:
        _real_keys(parts)
    except ValueError as err:
        return f"Error: {err}."
    return f"Pressed {keys} in '{win.Name[:50]}' (real keyboard)."


def scroll(direction="down", window=None, amount=5):
    """Scroll a window in the background."""
    win, error = _target(window)
    if error:
        return error
    import uiautomation as auto

    for control, _depth in auto.WalkControl(win, maxDepth=15):
        try:
            pattern = control.GetScrollPattern()
            if pattern and pattern.VerticallyScrollable:
                step = 4 if direction.lower() == "down" else 1          # Large increment / decrement
                for _ in range(max(1, int(amount) // 3)):
                    pattern.Scroll(2, step)                              # 2 = no horizontal change
                return f"Scrolled {direction} in '{win.Name[:50]}'."
        except Exception:
            continue
    # Fall back to a mouse-wheel message sent to the window's centre
    left, top, right, bottom = (win.BoundingRectangle.left, win.BoundingRectangle.top,
                                win.BoundingRectangle.right, win.BoundingRectangle.bottom)
    hwnd, _x, _y = _deepest_child(win.NativeWindowHandle, (left + right) // 2, (top + bottom) // 2)
    delta = (120 if direction.lower() == "up" else -120) * int(amount)
    lparam = (((top + bottom) // 2) & 0xFFFF) << 16 | (((left + right) // 2) & 0xFFFF)
    user32.PostMessageW(hwnd, 0x020A, (delta & 0xFFFF) << 16, lparam)
    return f"Scrolled {direction} in '{win.Name[:50]}' (background wheel message)."


def bring_to_front(window):
    """Switch to a window so the user can see it (only when the user asks)."""
    win, error = _target(window)
    if error:
        return error
    _bring_to_front(win)
    return f"Switched to '{win.Name[:60]}'."
