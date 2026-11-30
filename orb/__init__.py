"""
TEMPORARY: the particle orb as JARVIS's face, until you build your own.

To remove it: delete this whole "orb" folder. JARVIS notices it's gone and
carries on without a face (see start_orb in main.py).

How it works: a tiny local web server (127.0.0.1 only) serves orb.html and
streams JARVIS's state and voice level to it (Server-Sent Events), and a small
borderless Edge window shows it. It listens to jarvis/face.py, the same hook
your own face will use.

The orb animation is adapted from github.com/ethanplusai/jarvis (frontend/src/orb.ts)
by Ethan Rogers, used under its personal/non-commercial licence: see ORB_LICENSE.
three.js is MIT licensed: see lib/THREE_LICENSE.
"""

import json
import os
import queue
import shutil
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
WINDOW_SIZE = (460, 460)
_server = None
_window = None
_clients = []
_clients_lock = threading.Lock()
_last_state = "idle"


def _broadcast(event, data):
    global _last_state
    if event == "state":
        _last_state = data
    message = f"data: {json.dumps({'type': event, 'value': data})}\n\n".encode()
    with _clients_lock:
        clients = list(_clients)
    for q in clients:
        try:
            q.put_nowait(message)
        except queue.Full:
            pass                         # a slow window just skips a frame


class _Handler(BaseHTTPRequestHandler):
    FILES = {"/": ("orb.html", "text/html"),
             "/orb.js": ("orb.js", "text/javascript"),
             "/lib/three.module.min.js": ("lib/three.module.min.js", "text/javascript"),
             "/lib/three.core.min.js": ("lib/three.core.min.js", "text/javascript")}

    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path == "/events":
            return self._events()
        name, kind = self.FILES.get(self.path.split("?")[0], (None, None))
        if not name:
            self.send_response(404)
            self.end_headers()
            return
        with open(os.path.join(HERE, name), "rb") as f:
            body = f.read()
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _events(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        q = queue.Queue(maxsize=120)
        q.put(f"data: {json.dumps({'type': 'state', 'value': _last_state})}\n\n".encode())
        with _clients_lock:
            _clients.append(q)
        try:
            while True:
                try:
                    self.wfile.write(q.get(timeout=15))
                except queue.Empty:
                    self.wfile.write(b": keep-alive\n\n")
                self.wfile.flush()
        except OSError:
            pass                         # window closed
        finally:
            with _clients_lock:
                _clients.remove(q)


def _find_browser():
    for path in [r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                 r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
                 r"C:\Program Files\Google\Chrome\Application\chrome.exe"]:
        if os.path.exists(path):
            return path
    return shutil.which("msedge") or shutil.which("chrome")


def start(face, data_dir, open_window=True):
    """Start the orb server, connect it to JARVIS's face hook, open the window.
    Returns the orb's address."""
    global _server, _window
    if _server is None:
        _server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        threading.Thread(target=_server.serve_forever, name="orb", daemon=True).start()
        face.connect(_broadcast)
    url = f"http://127.0.0.1:{_server.server_address[1]}/"
    browser = _find_browser()
    if open_window and browser and _window is None:
        # Its own browser profile, so this is a separate window JARVIS can close
        profile = os.path.join(data_dir, "orb-window")
        _window = subprocess.Popen(
            [browser, f"--app={url}", f"--user-data-dir={profile}",
             f"--window-size={WINDOW_SIZE[0]},{WINDOW_SIZE[1]}", "--no-first-run",
             "--no-default-browser-check", "--disable-features=Translate"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return url


def stop():
    global _window
    if _window and _window.poll() is None:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(_window.pid)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    _window = None
