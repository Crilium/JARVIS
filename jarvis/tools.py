"""
JARVIS PC control: the actions JARVIS can take on this computer.

Each tool is a normal Python function plus a short description that tells the AI
what it does and when to use it. The AI picks a tool, main.py runs it here, and
the result goes back to the AI so it can tell you what happened.

To add your own tool: write a function, add it to TOOLS at the bottom with a
description, and (if it's risky) add its name to NEEDS_CONFIRMATION.
"""

import ctypes
import datetime
import difflib
import json
import os
import re
import subprocess
import threading
import time
import webbrowser
from pathlib import Path

from . import profile
from urllib.parse import quote_plus

# main.py replaces these so tools can ask you "are you sure?" and speak alerts
CONFIRM = lambda question: False          # noqa: E731  (deny if not wired up)
NOTIFY = lambda message: print(message)   # noqa: E731
LAST_USER_TEXT = ""                       # main.py sets this to what you last said

SCREENSHOT_FOLDER = Path.home() / "Pictures" / "JARVIS"

# Tools that ask "Are you sure, sir?" before running
NEEDS_CONFIRMATION = {"power"}

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


# ==========================================
# TIME
# ==========================================

def get_datetime():
    now = datetime.datetime.now()
    return now.strftime("It is %I:%M %p on %A, %d %B %Y.").replace(" 0", " ")


_timers = []
_timers_lock = threading.Lock()
TIMERS_FILE = profile.data_file("timers.json")   # timers survive restarts


def _load_timers():
    try:
        with open(TIMERS_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


def _save_timers(timers):
    with open(TIMERS_FILE, "w", encoding="utf-8") as f:
        json.dump(timers, f, indent=2)


def _start_timer(timer):
    """Ring when it's due; the timer is saved, so it survives JARVIS restarting."""
    def ring():
        with _timers_lock:
            _save_timers([t for t in _load_timers() if t["id"] != timer["id"]])
        NOTIFY(f"[warm] Sir, your {timer['label']} is done.")

    thread = threading.Timer(max(0.0, timer["ends_at"] - time.time()), ring)
    thread.daemon = True
    thread.start()
    _timers.append(thread)


def set_timer(minutes, label="timer"):
    minutes = float(minutes)
    if minutes <= 0:
        return "The timer length must be more than zero."
    timer = {"id": f"{time.time():.6f}", "label": label, "ends_at": time.time() + minutes * 60}
    with _timers_lock:
        _save_timers(_load_timers() + [timer])
    _start_timer(timer)
    nice = f"{minutes:g} minute" + ("" if minutes == 1 else "s")
    return f"Timer set: {label}, {nice}."


def resume_timers():
    """At startup: carry on with saved timers. Returns the labels of any that
    finished while JARVIS was off."""
    with _timers_lock:
        timers, now = _load_timers(), time.time()
        running = [t for t in timers if t["ends_at"] > now]
        _save_timers(running)
    for timer in running:
        _start_timer(timer)
    return [t["label"] for t in timers if t["ends_at"] <= now]


def running_timers():
    """[(label, minutes left)] for timers still counting down."""
    return [(t["label"], max(1, round((t["ends_at"] - time.time()) / 60)))
            for t in _load_timers() if t["ends_at"] > time.time()]


# ==========================================
# APPS
# ==========================================

_start_apps = None


def _apps():
    """Everything in the Start menu: {name: AppID}. Loaded once (~1 second)."""
    global _start_apps
    if _start_apps is None:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "Get-StartApps | Select-Object Name, AppID | ConvertTo-Json -Compress"],
            capture_output=True, text=True, encoding="utf-8", creationflags=_NO_WINDOW,
        ).stdout
        items = json.loads(out) if out.strip() else []
        if isinstance(items, dict):
            items = [items]
        _start_apps = {i["Name"]: i["AppID"] for i in items if i.get("Name")}
    return _start_apps


def _find_app(name):
    apps = _apps()
    wanted = name.lower().strip()
    lower = {n.lower(): n for n in apps}
    if wanted in lower:
        return lower[wanted]
    starts = [n for l, n in lower.items() if l.startswith(wanted)]
    if starts:
        return min(starts, key=len)
    contains = [n for l, n in lower.items() if wanted in l]
    if contains:
        return min(contains, key=len)
    close = difflib.get_close_matches(wanted, list(lower), n=1, cutoff=0.6)
    return lower[close[0]] if close else None


def _already_open(app_name):
    """An open window for this app, if there is one (so we don't steal focus)."""
    try:
        import uiautomation as auto
        wanted = app_name.lower()
        for window in auto.GetRootControl().GetChildren():
            if wanted in (window.Name or "").lower():
                return window.Name
    except Exception:
        pass
    return None


def open_app(name):
    match = _find_app(name)
    if match and _already_open(match):
        return (f"{match} is already open (left in the background; use bring_to_front only "
                f"if the user wants to see it).")
    if match:
        subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{_apps()[match]}"])
        return f"Opened {match}."
    try:
        os.startfile(name)          # e.g. "notepad", "calc", a full path
        return f"Opened {name}."
    except OSError:
        return f"I couldn't find an app called '{name}' in the Start menu."


def _running_exes():
    import psutil
    return {(p.info["name"] or "").lower() for p in psutil.process_iter(["name"])} - {""}


def _find_processes(name):
    """Main program(s) for an app name: 'steam' -> {'steam.exe'}, not its helpers."""
    running = _running_exes()
    wanted = name.lower().replace(" ", "")
    words = [w for w in name.lower().split() if len(w) > 2]
    # 1. exact match on the program name ("steam" -> steam.exe)
    exact = {e for e in running if e.removesuffix(".exe") in [wanted] + words}
    if exact:
        return exact
    # 2. otherwise anything containing the name ("photo" -> photoshop.exe)
    return {e for e in running if wanted in e.removesuffix(".exe")}


def close_app(name, force=False):
    """Close an app. Politely by default (it can still ask to save your work);
    force=True ends it immediately, along with its helper processes."""
    exes = _find_processes(name)
    if not exes:
        return f"'{name}' doesn't appear to be running."
    for exe in exes:
        cmd = ["taskkill", "/IM", exe] + (["/F", "/T"] if force else [])
        subprocess.run(cmd, capture_output=True, creationflags=_NO_WINDOW)

    # Give it a moment, then check it really closed
    for _ in range(10):
        time.sleep(0.3)
        still = exes & _running_exes()
        if not still:
            return f"Closed {name}."
    if force:
        return f"Error: {name} would not close even when forced."
    return (f"Error: {name} is still running - it's probably in the background or "
            f"system tray and ignored the request to close. It can be force-closed if the "
            f"user wants (unsaved work would be lost; they'll be asked to confirm).")


# ==========================================
# WEB
# ==========================================

BROWSERS = {"chrome": "chrome.exe", "google chrome": "chrome.exe", "edge": "msedge.exe",
            "microsoft edge": "msedge.exe", "firefox": "firefox.exe", "brave": "brave.exe",
            "opera": "opera.exe"}
SITE_NAMES = {"youtube": "youtube.com", "google": "google.com", "gmail": "mail.google.com",
              "reddit": "reddit.com", "twitch": "twitch.tv", "netflix": "netflix.com",
              "github": "github.com", "amazon": "amazon.com", "wikipedia": "wikipedia.org",
              "chatgpt": "chatgpt.com", "claude": "claude.ai", "spotify": "open.spotify.com",
              "discord": "discord.com/app", "twitter": "x.com", "x": "x.com",
              "facebook": "facebook.com", "instagram": "instagram.com"}


def _browser_path(name):
    """Full path to a browser's program, from Windows' App Paths registry."""
    import winreg

    exe = BROWSERS.get(name.lower().strip())
    if not exe:
        return None
    for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(root, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe}") as key:
                path = winreg.QueryValue(key, None)
                if path and os.path.exists(path):
                    return path
        except OSError:
            continue
    return None


def open_website(url, browser=None):
    """Open a website, optionally in a specific browser (it opens as a new tab)."""
    url = url.strip()
    url = SITE_NAMES.get(url.lower().removesuffix(".com"), url)
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    if browser and browser.lower() not in ("default", "browser"):
        path = _browser_path(browser)
        if not path:
            return f"Error: {browser} doesn't seem to be installed."
        subprocess.Popen([path, url])
        return f"Opened {url} in {browser}."
    webbrowser.open(url)
    return f"Opened {url}."


SEARCH_SITES = {
    "google": "https://www.google.com/search?q=",
    "youtube": "https://www.youtube.com/results?search_query=",
    "wikipedia": "https://en.wikipedia.org/w/index.php?search=",
    "amazon": "https://www.amazon.com/s?k=",
    "reddit": "https://www.reddit.com/search/?q=",
}


def spotify_search(query):
    """Open Spotify on a search for a song, artist, album, playlist or genre."""
    try:
        os.startfile("spotify:search:" + quote_plus(query).replace("+", "%20"))
    except OSError:
        return "Error: Spotify doesn't seem to be installed."
    return (f"Spotify is showing results for '{query}'. (I can open the search, but the "
            f"user has to click play on what they want.)")


def web_search(query, site="google"):
    base = SEARCH_SITES.get(site.lower(), SEARCH_SITES["google"])
    webbrowser.open(base + quote_plus(query))
    return f"Searched {site} for '{query}'."


# ==========================================
# VOLUME AND MEDIA (simulated media keys)
# ==========================================

_KEYS = {"volume_up": 0xAF, "volume_down": 0xAE, "mute": 0xAD,
         "play_pause": 0xB3, "next": 0xB0, "previous": 0xB1, "stop": 0xB2}


def _press(key, times=1):
    for _ in range(times):
        ctypes.windll.user32.keybd_event(_KEYS[key], 0, 0, 0)
        ctypes.windll.user32.keybd_event(_KEYS[key], 0, 2, 0)
        time.sleep(0.01)


def volume(action, amount=None):
    """action: up, down, mute, or set. amount: percent."""
    action = action.lower()
    if action == "mute":
        _press("mute")
        return "Toggled mute."
    if action == "set":
        level = max(0, min(100, int(amount if amount is not None else 50)))
        _press("volume_down", 50)           # go to zero, then up (each press = 2%)
        _press("volume_up", round(level / 2))
        return f"Volume set to {level} percent."
    if action in ("up", "down"):
        step = int(amount) if amount else 10
        _press(f"volume_{action}", max(1, round(step / 2)))
        return f"Volume turned {action} about {step} percent."
    return "Unknown volume action."


def media(action):
    """action: play_pause, next, previous, stop."""
    action = action.lower().replace(" ", "_").replace("/", "_")
    if action in ("play", "pause", "resume"):
        action = "play_pause"
    if action == "skip":
        action = "next"
    if action not in _KEYS:
        return "Unknown media action."
    _press(action)
    return f"Media: {action.replace('_', '/')}."


# ==========================================
# SYSTEM
# ==========================================

def take_screenshot():
    from PIL import ImageGrab

    SCREENSHOT_FOLDER.mkdir(parents=True, exist_ok=True)
    path = SCREENSHOT_FOLDER / datetime.datetime.now().strftime("screenshot_%Y-%m-%d_%H-%M-%S.png")
    ImageGrab.grab(all_screens=True).save(path)
    return f"Screenshot saved to {path}."


# ==========================================
# SCREEN VISION (stays on your PC: Gemma looks at the screenshots locally)
# ==========================================

OLLAMA_URL = "http://localhost:11434/api/chat"
VISION_MODEL = "gemma4:12b"        # main.py keeps this in sync with its MODEL
OLLAMA_OPTIONS = {"num_ctx": 12288}  # main.py keeps these in sync too
OLLAMA_KEEP_ALIVE = "5m"
VISION_MAX_SIZE = 1600             # shrink screenshots to this size (smaller = less accurate)
VISION_MAX_WORDS = 250             # cap on the description length (tokens); shorter = faster

try:   # real pixel coordinates on high-DPI / scaled displays
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass


def _monitors():
    """Monitor rectangles (left, top, right, bottom): main screen first, then left to right."""
    from ctypes import wintypes

    found = []

    class MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                    ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]

    def callback(handle, _dc, _rect, _data):
        info = MONITORINFO()
        info.cbSize = ctypes.sizeof(MONITORINFO)
        ctypes.windll.user32.GetMonitorInfoW(handle, ctypes.byref(info))
        r = info.rcMonitor
        found.append(((r.left, r.top, r.right, r.bottom), bool(info.dwFlags & 1)))
        return True

    proto = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p,
                               ctypes.POINTER(wintypes.RECT), ctypes.c_double)
    ctypes.windll.user32.EnumDisplayMonitors(None, None, proto(callback), 0)
    found.sort(key=lambda m: (not m[1], m[0][0]))
    return [rect for rect, _primary in found]


# "Cloud eyes": hard screen questions go to Claude, easy ones stay on your PC.
# Hard = reading exact text, errors, code, numbers, small details, or when Gemma
# says it can't make something out. Set False to keep all screenshots local.
CLOUD_EYES = True
_HARD_WORDS = re.compile(
    r"\b(read|reading|text|says?|said|error|errors|exception|warning|message|code|"
    r"line|lines|number|numbers|exact|exactly|word|words|spell|small|tiny|detail|"
    r"details|fix|debug|bug|traceback|log|value|values|price|formula|translate)\b", re.I)
_GEMMA_STRUGGLED = re.compile(
    r"unreadable|can(no|')t (read|make out|see)|unable to (read|see|make out)|"
    r"too small|blurr|illegible|not legible|not clear", re.I)


def look_at_screen(question, screen="all", detail="normal"):
    """Screenshot the screen(s) and describe them: Gemma locally, Claude for hard cases."""
    from . import cloud

    images, labels = _grab_screens(screen)
    prompt = (f"These are screenshots of the user's computer, in this order: "
              f"{', '.join(labels)}.\nQuestion: {question}")
    where = ", ".join(labels)
    hard = detail == "high" or bool(_HARD_WORDS.search(question))
    use_cloud = CLOUD_EYES and cloud.available()

    if hard and use_cloud:
        try:
            seen = cloud.look(images, prompt, _VISION_SYSTEM)
            return f"What's on the screen ({where}, seen in detail): {seen}"
        except cloud.CloudError as error:
            print(f"(Cloud eyes unavailable: {error} Looking locally.)")

    seen = _look_local(images, prompt)
    if use_cloud and not hard and _GEMMA_STRUGGLED.search(seen):
        print("(Hard to make out locally - taking a closer look with the cloud.)")
        try:
            seen = cloud.look(images, prompt, _VISION_SYSTEM)
            return f"What's on the screen ({where}, seen in detail): {seen}"
        except cloud.CloudError:
            pass
    return f"What's on the screen ({where}): {seen}"


_VISION_SYSTEM = (
    "You look at screenshots of the user's PC screens and report what is actually "
    "visible. Be accurate and specific: name the apps, windows, and content you see, "
    "and quote on-screen text exactly when it matters (error messages, titles, "
    "numbers). Say which screen something is on when there are several. Never guess "
    "at text you can't read; say it's unreadable. Answer the question directly in "
    "plain text, in 2 to 4 short sentences unless the question needs exact text read "
    "out. No markdown. Skip anything irrelevant to the question.")


def _grab_screens(screen):
    """Screenshots as base64 JPEGs, plus a label for each."""
    import base64
    import io

    from PIL import ImageGrab

    monitors = _monitors()
    if str(screen).lower() in ("main", "primary", "1"):
        chosen = [0]
    elif str(screen).lower() in ("second", "secondary", "other", "2") and len(monitors) > 1:
        chosen = [1]
    else:
        chosen = list(range(len(monitors)))

    images, labels = [], []
    for i in chosen:
        shot = ImageGrab.grab(bbox=monitors[i], all_screens=True).convert("RGB")
        shot.thumbnail((VISION_MAX_SIZE, VISION_MAX_SIZE))
        buffer = io.BytesIO()
        shot.save(buffer, format="JPEG", quality=85)
        images.append(base64.b64encode(buffer.getvalue()).decode())
        labels.append("main screen" if i == 0 else f"screen {i + 1}")
    return images, labels


def _look_local(images, prompt):
    """Gemma's vision, on this PC."""
    import requests

    response = requests.post(OLLAMA_URL, timeout=180, json={
        "model": VISION_MODEL, "stream": False, "think": False,
        "messages": [
            {"role": "system", "content": _VISION_SYSTEM},
            {"role": "user", "content": prompt, "images": images},
        ],
        "options": {**OLLAMA_OPTIONS, "num_predict": VISION_MAX_WORDS},
        "keep_alive": OLLAMA_KEEP_ALIVE,
    })
    response.raise_for_status()
    return response.json()["message"]["content"].strip()


def lock_computer():
    ctypes.windll.user32.LockWorkStation()
    return "Computer locked."


def system_status():
    import psutil

    parts = [f"CPU {psutil.cpu_percent(interval=0.5):.0f}% busy",
             f"memory {psutil.virtual_memory().percent:.0f}% used",
             f"C drive {psutil.disk_usage('C:/').percent:.0f}% full"]
    battery = psutil.sensors_battery()
    if battery:
        plug = "charging" if battery.power_plugged else "on battery"
        parts.append(f"battery {battery.percent:.0f}% ({plug})")
    try:
        gpu = subprocess.run(
            ["nvidia-smi", "--query-gpu=utilization.gpu,temperature.gpu",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=3, creationflags=_NO_WINDOW,
        ).stdout.strip().splitlines()[0].split(",")
        parts.append(f"GPU {gpu[0].strip()}% busy at {gpu[1].strip()} degrees C")
    except Exception:
        pass
    return "; ".join(parts) + "."


FOLDERS = {
    "downloads": Path.home() / "Downloads",
    "documents": Path.home() / "Documents",
    "desktop": Path.home() / "Desktop",
    "pictures": Path.home() / "Pictures",
    "music": Path.home() / "Music",
    "videos": Path.home() / "Videos",
    "screenshots": SCREENSHOT_FOLDER,
}


def open_folder(name):
    path = FOLDERS.get(name.lower().strip())
    if path is None:
        path = Path(name)
    if not path.exists():
        return f"I couldn't find the folder '{name}'."
    os.startfile(path)
    return f"Opened {path}."


def power(action):
    """action: shutdown, restart, sleep. Always confirmed first."""
    action = action.lower().replace(" ", "")
    if action in ("shutdown", "poweroff", "turnoff"):
        subprocess.run(["shutdown", "/s", "/t", "15"], creationflags=_NO_WINDOW)
        return "Shutting down in 15 seconds. Say or type 'cancel shutdown' to stop it."
    if action in ("restart", "reboot"):
        subprocess.run(["shutdown", "/r", "/t", "15"], creationflags=_NO_WINDOW)
        return "Restarting in 15 seconds. Say or type 'cancel shutdown' to stop it."
    if action == "sleep":
        subprocess.Popen(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"])
        return "Going to sleep."
    if action == "cancel":
        subprocess.run(["shutdown", "/a"], creationflags=_NO_WINDOW)
        return "Shutdown cancelled."
    return "Unknown power action."


def phone_notify(title, text="", page=None):
    """Send a notification to the PhoneBox panel on the phone (local agent, no key needed)."""
    import json
    import urllib.error
    import urllib.request
    body = {"title": str(title)[:80], "text": str(text)[:300], "level": "ok"}
    if page:
        body["page"] = str(page)
    request = urllib.request.Request(
        "http://127.0.0.1:8765/api/notify",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=3):
            return "Sent to the phone."
    except (urllib.error.URLError, OSError):
        return "The PhoneBox agent isn't running on this PC, so nothing was sent to the phone."


# ==========================================
# TOOL LIST (what the AI sees)
# ==========================================

def _tool(func, description, **params):
    required = [p for p, spec in params.items() if not spec.pop("optional", False)]
    return {
        "type": "function",
        "function": {
            "name": func.__name__,
            "description": description,
            "parameters": {"type": "object", "properties": params, "required": required},
        },
    }


FUNCTIONS = {f.__name__: f for f in (
    get_datetime, set_timer, open_app, close_app, open_website, web_search, spotify_search,
    volume, media, take_screenshot, look_at_screen, lock_computer, system_status,
    open_folder, power, phone_notify,
)}

TOOLS = [
    _tool(get_datetime, "Get the current time and date."),
    _tool(phone_notify, "Buzz Aaron's phone with a notification on the PhoneBox panel. Only "
                        "when he asks to be reminded or alerted on his phone.",
          title={"type": "string", "description": "Short heading, e.g. 'Tea'"},
          text={"type": "string", "optional": True, "description": "Optional detail"},
          page={"type": "string", "optional": True,
                "description": "Optional PhoneBox page to switch to, e.g. 'feeds'"}),
    _tool(set_timer, "Set a countdown timer that alerts the user when it ends.",
          minutes={"type": "number", "description": "Length in minutes (0.5 = 30 seconds)"},
          label={"type": "string", "description": "What the timer is for, e.g. 'tea'",
                 "optional": True}),
    _tool(open_app, "Open/launch an application installed on the PC.",
          name={"type": "string", "description": "App name, e.g. 'Spotify', 'Discord', 'Steam'"}),
    _tool(close_app, "Close a running application.",
          name={"type": "string", "description": "App name, e.g. 'Spotify'"},
          force={"type": "boolean", "optional": True,
                 "description": "Force-close. Only if a normal close failed and the user wants it."}),
    _tool(open_website, "Open a website. ALWAYS use this for any website, including 'open "
                        "YouTube in Chrome': pass the browser instead of opening the browser "
                        "and typing into it.",
          url={"type": "string", "description": "e.g. 'youtube.com' or 'youtube'"},
          browser={"type": "string", "optional": True,
                   "enum": ["chrome", "edge", "firefox", "brave", "opera"],
                   "description": "Only if the user named a browser"}),
    _tool(web_search, "Open a search in the user's browser (Google, YouTube, Wikipedia, Amazon, "
                      "Reddit). ONLY when the user explicitly asks to search, look up, or find "
                      "something online. You cannot read the results. Never use it to answer "
                      "questions; answer those from your own knowledge.",
          query={"type": "string"},
          site={"type": "string", "enum": list(SEARCH_SITES), "optional": True}),
    _tool(spotify_search, "Open Spotify on a search for music: a song, artist, album, "
                          "playlist, mood or genre (e.g. 'lofi', 'Queen', 'workout mix').",
          query={"type": "string"}),
    _tool(volume, "Change the PC's sound volume.",
          action={"type": "string", "enum": ["up", "down", "mute", "set"],
                  "description": "'mute' toggles mute on/off"},
          amount={"type": "integer", "description": "Percent: how much to change, or the level for 'set'",
                  "optional": True}),
    _tool(media, "Control music/video playback (Spotify, YouTube, etc.).",
          action={"type": "string", "enum": ["play_pause", "next", "previous", "stop"]}),
    _tool(take_screenshot, "Take a screenshot of all screens and save it as a file."),
    _tool(look_at_screen,
          "LOOK at the user's screens and see what's on them. Use whenever the user refers "
          "to something on screen: 'what's this', 'what am I looking at', 'read this', "
          "'what does this error mean', 'help me with this', 'which game is this'.",
          question={"type": "string",
                    "description": "What to find out, in full, e.g. 'What does the error "
                                   "message say?' or 'Describe what's on screen'"},
          screen={"type": "string", "enum": ["all", "main", "second"], "optional": True,
                  "description": "Which monitor; default all"},
          detail={"type": "string", "enum": ["normal", "high"], "optional": True,
                  "description": "'high' when exact text, code, errors, numbers or small "
                                 "details must be read accurately"}),
    _tool(lock_computer, "Lock the computer (Windows lock screen)."),
    _tool(system_status, "Report CPU, memory, disk, battery and GPU usage."),
    _tool(open_folder, "Open a folder in File Explorer.",
          name={"type": "string",
                "description": "downloads, documents, desktop, pictures, music, videos, screenshots, or a full path"}),
    _tool(power, "Shut down, restart, or sleep the computer, or cancel a pending shutdown.",
          action={"type": "string", "enum": ["shutdown", "restart", "sleep", "cancel"]}),
]


# ---- Keyboard and mouse control (desktop.py) ----
from . import desktop  # noqa: E402
from .log import log  # noqa: E402

desktop.CONFIRM = lambda question: CONFIRM(question)   # use main.py's yes/no prompt
_DESKTOP = (desktop.list_controls, desktop.click_control, desktop.set_text, desktop.use_menu,
            desktop.click_by_sight, desktop.hover_by_sight, desktop.look_at_window, desktop.scroll,
            desktop.press_keys, desktop.bring_to_front)
for _f in _DESKTOP:
    FUNCTIONS[_f.__name__] = _f
# Actions that must leave the user's active window alone
_BACKGROUND_TOOLS = {"list_controls", "click_control", "set_text", "use_menu",
                     "click_by_sight", "look_at_window", "scroll"}

_WINDOW = {"type": "string", "optional": True,
           "description": "Which app window, by part of its title (e.g. 'Calculator', "
                          "'Discord'). Omit to keep using the same window as last time."}

TOOLS += [
    _tool(desktop.list_controls, "List the named buttons, menus, links, tabs and text boxes "
                                 "in an app window, so you know what can be clicked.",
          window=dict(_WINDOW)),
    _tool(desktop.click_control, "Press a button/menu item/link/tab/checkbox in an app window "
                                 "by its name (from list_controls). Works in the background.",
          name={"type": "string"}, window=dict(_WINDOW)),
    _tool(desktop.set_text, "Fill in a text box in an app window (search box, message box, "
                            "form field). Works in the background without the keyboard.",
          text={"type": "string"},
          box={"type": "string", "optional": True,
               "description": "Name of the text box if there are several"},
          window=dict(_WINDOW),
          append={"type": "boolean", "optional": True,
                  "description": "Add to the existing text instead of replacing it"},
          press_enter={"type": "boolean", "optional": True,
                       "description": "Press Enter afterwards (e.g. to search)"}),
    _tool(desktop.use_menu, "Use an app's menus in order instead of keyboard shortcuts, "
                            "e.g. 'File > Save', 'Edit > Select all', 'View > Zoom > Zoom in'.",
          path={"type": "string"}, window=dict(_WINDOW)),
    _tool(desktop.click_by_sight, "Click something in an app window by how it LOOKS (use when "
                                  "list_controls doesn't show it: Discord, Spotify, games, web "
                                  "pages). Works even if the window is behind others.",
          target={"type": "string", "description": "Describe it clearly, e.g. 'the search "
                                                   "box at the top', 'the green Play button'"},
          window=dict(_WINDOW),
          button={"type": "string", "enum": ["left", "right", "double"], "optional": True}),
    _tool(desktop.hover_by_sight, "Move the REAL mouse pointer over something, for controls "
                                  "that only appear on hover (video players like YouTube, "
                                  "hidden menus). Asks the user to borrow the mouse. After it, "
                                  "look_at_window and click_by_sight.",
          target={"type": "string", "description": "e.g. 'the middle of the video'"},
          window=dict(_WINDOW)),
    _tool(desktop.look_at_window, "Look at one app window (even if it's behind other windows) "
                                  "and answer a question about it, e.g. to check a result.",
          question={"type": "string"}, window=dict(_WINDOW)),
    _tool(desktop.scroll, "Scroll an app window up or down in the background.",
          direction={"type": "string", "enum": ["up", "down"]}, window=dict(_WINDOW),
          amount={"type": "integer", "optional": True}),
    _tool(desktop.press_keys, "Press a keyboard shortcut (e.g. 'ctrl+s', 'alt+tab'). Needs the "
                              "real keyboard, so only works if the user allowed it; prefer "
                              "use_menu.",
          keys={"type": "string"}, window=dict(_WINDOW)),
    _tool(desktop.bring_to_front, "Switch to a window so the user can see it. Only when the "
                                  "user asks to see or switch to it.",
          window={"type": "string"}),
]


# ---- Step-by-step operator for ANY app (app_agent.py) ----
from . import app_agent  # noqa: E402

FUNCTIONS["operate_app"] = app_agent.operate_app
TOOLS.append(app_agent.TOOL)
_BACKGROUND_TOOLS.add("operate_app")

# ---- Claude designs in the running SolidCraft (claude_solidcraft.py) ----
from . import claude_solidcraft  # noqa: E402

FUNCTIONS["ask_claude_solidcraft"] = claude_solidcraft.ask_claude_solidcraft
TOOLS.append(claude_solidcraft.TOOL)

# ---- SolidCraft 3D modelling (solidcraft.py) ----
from . import solidcraft  # noqa: E402

FUNCTIONS["solidcraft_make"] = solidcraft.solidcraft_make
TOOLS.append(solidcraft.TOOL)


def give_focus_back(hwnd):
    """Make hwnd the active window again. Windows normally refuses this unless we're
    in front, so we briefly attach to the app that took focus (a standard workaround)."""
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    current = user32.GetForegroundWindow()
    their_thread = user32.GetWindowThreadProcessId(current, None)
    our_thread = kernel32.GetCurrentThreadId()
    attached = their_thread != our_thread and user32.AttachThreadInput(our_thread, their_thread, True)
    try:
        user32.SetForegroundWindow(hwnd)
        user32.BringWindowToTop(hwnd)
    finally:
        if attached:
            user32.AttachThreadInput(our_thread, their_thread, False)
    return user32.GetForegroundWindow() == hwnd


def describe_call(name, args):
    shown = ", ".join(f"{v}" for v in args.values())
    return f"{name}({shown})"


def run(name, args):
    """Run a tool by name. Returns a short text result for the AI."""
    func = FUNCTIONS.get(name)
    if func is None:
        return f"Error: there is no tool called {name}."
    args = args or {}
    question = None
    if name in NEEDS_CONFIRMATION and args.get("action") != "cancel":
        question = f"Are you sure you want me to {args.get('action', name)} the computer, sir?"
    if name == "close_app" and args.get("force"):
        # If the user just said "yes" / "force it" to JARVIS's offer, that's the confirmation
        said = set(LAST_USER_TEXT.lower().replace(",", " ").split())
        if not said & {"yes", "yeah", "yep", "sure", "force", "please", "ok", "okay", "do"}:
            question = f"Force-close {args.get('name', 'it')}? Any unsaved work will be lost, sir."
    if question:
        if not CONFIRM(question):
            return ("Cancelled by the user: they said no (or didn't answer) at the "
                    "confirmation prompt, so nothing was done. Nothing failed. Just say "
                    "briefly that you've cancelled it.")
    keep_focus = name in _BACKGROUND_TOOLS and not desktop.real_active()
    users_window = ctypes.windll.user32.GetForegroundWindow() if keep_focus else None
    try:
        return func(**args)
    except TypeError as error:
        return f"Error: wrong details for {name}: {error}"
    except Exception as error:
        log.exception("Tool %s failed", name)
        return f"Error while running {name}: {error}"
    finally:
        # Some apps jump to the front when used, even from the background.
        # Give the user's window back so JARVIS never interrupts what they're doing.
        if users_window and ctypes.windll.user32.GetForegroundWindow() != users_window:
            time.sleep(0.15)
            give_focus_back(users_window)
