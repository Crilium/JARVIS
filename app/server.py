"""
The private web server behind JARVIS's app window.

The window (app.py, pywebview) shows app/ui/index.html from here. The page talks
to JARVIS through:
    POST /api/<action>  JSON in, JSON out (setup, settings, typed messages, mute...)
    GET  /events        a live stream: face state and voice level, the transcript,
                        startup status and download progress

Safety: it only listens on 127.0.0.1, on a random port; every API call and the
event stream need a secret token that only the window's page is given; and
requests must name 127.0.0.1 as the host, so a website can't reach it through a
DNS-rebinding trick.
"""

import json
import os
import queue
import re
import secrets
import shutil
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import requests

from jarvis import cloud, face, fishspeech, gemma, online_voice, profile, settings, updater, voice
from jarvis.log import log

UI_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ui")
ORB_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "orb")


def _model_name(text):
    """An Ollama model name like 'gemma4:12b' or 'user/model:tag', or "" if it isn't one."""
    name = str(text).strip()
    return name if re.fullmatch(r"[A-Za-z0-9][\w.\-/]*(:[\w.\-]+)?", name) and len(name) <= 80 else ""
TYPES = {".html": "text/html", ".js": "text/javascript", ".css": "text/css",
         ".png": "image/png", ".svg": "image/svg+xml", ".ico": "image/x-icon"}


# The settings the setup wizard may change (anything else is refused there)
SETUP_SETTINGS = {"ask_permission", "real_mouse", "voice_replies", "pause_media",
                  "sound_effects", "animations", "face", "semantic_memory",
                  "auto_remember", "proactive", "claude_advisor", "voice_engine",
                  "fish_speech_folder", "fish_online_voice", "elevenlabs_voice"}


class AppServer:
    def __init__(self, core):
        """core: the main module (JARVIS's brain, queues and settings)."""
        self.core = core
        self.token = secrets.token_urlsafe(24)
        self.clients = []
        self.lock = threading.Lock()
        self.status = "waiting for setup" if core.needs_setup() else "starting"
        self.window = None                 # set by app.py
        self.started = False
        self.http = None
        self.mic_lock = threading.Lock()   # one microphone check at a time
        self._widgets_started = False      # default widgets opened yet?
        face.connect(self._face_event)

    # ---------- events to the page ----------

    def _face_event(self, event, data):
        self.send(event, data)

    def send(self, event, data=None):
        message = f"data: {json.dumps({'type': event, 'value': data})}\n\n".encode()
        with self.lock:
            clients = list(self.clients)
        for q in clients:
            try:
                q.put_nowait(message)
            except queue.Full:
                pass

    def set_status(self, status):
        self.status = status
        self.send("status", status)

    # ---------- running JARVIS behind the window ----------

    def start_jarvis(self):
        if self.started:
            return
        self.started = True

        def run():
            try:
                self.set_status("starting")
                self.core.start_engines(ask_about_mic=False)
                self.set_status("ready")
                if self.core.LEARN_VOICE_AT_START:   # chosen in setup: needs the mic, so now
                    self.core.LEARN_VOICE_AT_START = False
                    self.core.handle("learn my voice")
                if self.core.INTERVIEW_AT_START:
                    self.core.interview()
                self.core.listen_loop()
            except Exception:
                log.exception("JARVIS stopped with an error")
                self.set_status("error")
                return
            self.set_status("powered down")
            if self.window:                       # he was told to power down
                from jarvis import docking
                docking.undock_all()              # apps get their own windows back first
                self.window.destroy()
        threading.Thread(target=run, name="jarvis", daemon=True).start()

    # ---------- the API the page calls ----------

    def api_state(self, _):
        return {"needs_setup": self.core.needs_setup(), "status": self.status,
                "name": profile.NAME, "call_me": profile.CALL_ME,
                "voice_on": self.core.SPEAK_REPLIES, "muted": voice.MUTED,
                "brain": self.core.BRAIN, "connection": cloud.CONNECTION,
                "claude_code": bool(cloud.find_claude_code()),
                "api_key_saved": bool(cloud.get_api_key()),
                "face": face.current, "face_style": self.core.FACE,
                "ui": self.core.ui_prefs(), **self._ollama()}

    def _ollama(self):
        try:
            tags = requests.get("http://localhost:11434/api/tags", timeout=2).json()
            names = [m["name"] for m in tags.get("models", [])]
            return {"ollama": "running", "gemma": gemma.MODEL in names,
                    "gemma_model": gemma.MODEL, "local_models": names}
        except requests.exceptions.RequestException:
            installed = shutil.which("ollama") or os.path.exists(os.path.expandvars(
                r"%LOCALAPPDATA%\Programs\Ollama\ollama.exe"))
            return {"ollama": "installed" if installed else "missing", "gemma": False,
                    "gemma_model": gemma.MODEL, "local_models": []}

    def api_mics(self, _):
        saved = voice._saved_mic()
        with self.mic_lock:
            # Rescanning restarts the audio system, so only before JARVIS is listening
            mics = voice.available_mics(rescan=not self.started)
        return [{"name": name, "saved": name == saved} for _, name in mics]

    def api_mic_level(self, body):
        if self.started:
            return {"level": None}          # JARVIS is using the mic; don't open another
        with self.mic_lock:
            for index, name in voice.available_mics(rescan=False):
                if name == body.get("name"):
                    level = voice._mic_level(index, seconds=0.25)
                    return {"level": None if level is None else min(1.0, level / 12000)}
        return {"level": None}

    def api_setup(self, body):
        """The setup wizard's answers. Saves everything, then starts JARVIS."""
        name = " ".join(str(body.get("name", "")).split())
        if not name:
            return {"error": "Please tell JARVIS your name."}
        profile.NAME = name
        call_me = str(body.get("call_me", "sir")).strip()
        profile.CALL_ME = "" if call_me.lower() == "nothing" else (call_me or "sir")
        profile.SPEECH_HINTS = " ".join(str(body.get("hints", "")).split())
        if body.get("mic"):
            voice.choose_mic(body["mic"])
        choice = body.get("brain", "api_key")
        if choice == "api_key" and body.get("api_key"):
            key = str(body["api_key"]).strip()
            if not key.startswith("sk-ant-"):
                return {"error": "That doesn't look like a Claude API key (they start "
                                 "with sk-ant-)."}
            cloud.save_api_key(key)
        cloud.CONNECTION = {"api_key": "api_key", "subscription": "subscription"}.get(
            choice, "none")
        self.core.BRAIN = "gemma" if choice == "gemma" else "claude"
        if body.get("local_model"):
            model = _model_name(body["local_model"])
            if not model:
                return {"error": "That isn't an Ollama model name (e.g. gemma4:12b)."}
            gemma.set_model(model)
        self.core.INTERVIEW_AT_START = bool(body.get("interview"))
        self.core.LEARN_VOICE_AT_START = bool(body.get("learn_voice"))
        for engine, key in (body.get("voice_keys") or {}).items():
            if str(key).strip():
                result = self.api_save_voice_key({"engine": engine, "key": key})
                if result.get("error"):
                    return result
        chosen = body.get("settings") or {}
        if isinstance(chosen, dict):
            for name, value in chosen.items():
                if name in SETUP_SETTINGS:              # only what the wizard offers
                    settings.change_setting(name, str(value))
        settings.save()
        log.info("Setup finished in the app window (brain: %s)", choice)
        self.start_jarvis()
        return {"ok": True}

    def api_setup_extras(self, _):
        """What the wizard's voice and extras steps can offer on this PC."""
        from jarvis import google_mcp, memory
        ollama = self._ollama()
        if google_mcp.is_set_up():
            google = "connected"
        elif os.path.exists(google_mcp.CLIENT_FILE):
            google = "ready"
        else:
            google = "needs_client"
        return {"speaker_model": os.path.isdir(voice.SPEAKER_MODEL),
                "ollama": ollama["ollama"], "local_models": ollama.get("local_models", []),
                "embed_model": memory.EMBED_MODEL, "google": google,
                "data_dir": profile.DATA_DIR,
                "voice_keys": {e: online_voice.has_key(e) for e in online_voice.KEYRING_USERS},
                "fish_local": fishspeech.why_unavailable()}

    def api_google_login(self, _):
        """Sign in to Google for Gmail and Calendar: opens the browser, and the page
        hears how it went as a "google" event."""
        from jarvis import google_mcp
        if not os.path.exists(google_mcp.CLIENT_FILE):
            return {"error": "google_client.json isn't in the data folder yet."}

        def sign_in():
            try:
                google_mcp.login()
                self.send("google", "connected")
            except Exception as error:
                log.warning("Google sign-in failed: %s", error)
                self.send("google", "failed")
        threading.Thread(target=sign_in, name="google-login", daemon=True).start()
        return {"ok": True}

    def api_update_check(self, _):
        """Settings > Updates > Check now: is there a newer release on GitHub?"""
        found = updater.check()
        return {key: found[key] for key in ("current", "latest", "available", "why", "git")}

    def api_update_install(self, _):
        """The Install button (the click is the user's yes). Installs the release the
        last check found, then restarts JARVIS the way "restart yourself" does."""
        found = updater.last_check()
        if not found.get("available"):
            return {"error": "There's no update to install. Press Check now first."}
        try:
            updater.install(found["zip_url"], found["latest"])
        except Exception as error:
            log.exception("Update failed")
            return {"error": f"The update didn't work and nothing was changed. {error}"}
        self.core.typed.put("restart yourself")
        return {"ok": True}

    def api_settings(self, _):
        return settings.describe_all()

    def api_set_setting(self, body):
        return {"message": settings.change_setting(body.get("name"), body.get("value"))}

    def api_set_mic(self, body):
        ok = voice.choose_mic(body.get("name"))
        return {"ok": ok}

    def api_save_api_key(self, body):
        key = str(body.get("api_key", "")).strip()
        if not key.startswith("sk-ant-"):
            return {"error": "That doesn't look like a Claude API key (they start with sk-ant-)."}
        cloud.save_api_key(key)
        return {"ok": True}

    def api_save_voice_key(self, body):
        """An online voice's API key (Fish Audio or ElevenLabs), kept in Windows
        Credential Manager."""
        engine, key = body.get("engine"), str(body.get("key", "")).strip()
        if engine not in online_voice.KEYRING_USERS:
            return {"error": "Unknown voice service."}
        if len(key) < 16 or any(c.isspace() for c in key):
            return {"error": f"That doesn't look like a {online_voice.NAMES[engine]} API key."}
        online_voice.save_key(engine, key)
        return {"ok": True}

    def api_send(self, body):
        text = " ".join(str(body.get("text", "")).split())
        if text:
            self.core.typed.put(text)
        return {"ok": bool(text)}

    def api_answer(self, body):
        """The Yes/No buttons on one of JARVIS's questions."""
        self.core.answer_by_button(bool(body.get("yes")))
        return {"ok": True}

    def api_mute(self, body):
        voice.MUTED = bool(body.get("muted"))
        face.note("microphone off" if voice.MUTED else "microphone on")
        return {"muted": voice.MUTED}

    def api_voice_sample_status(self, _):
        from jarvis import fishspeech
        return {"status": fishspeech.sample_status(), "path": fishspeech.VOICE_SAMPLE}

    def api_import_voice_file(self, body):
        """Choose the voice sample's recording (.wav) or its words (.txt) in a
        Windows file dialog; both are copied into JARVIS's voice folder."""
        from jarvis import fishspeech
        wav = body.get("which") == "wav"
        if not self.window:
            return {"error": "Choosing files only works in JARVIS's own window."}
        import webview
        picked = self.window.create_file_dialog(
            webview.FileDialog.OPEN,
            file_types=("Recordings (*.wav)" if wav else "Text files (*.txt;*.lab)",))
        if not picked:
            return {"cancelled": True, "status": fishspeech.sample_status(),
                    "path": fishspeech.VOICE_SAMPLE}
        path = picked[0] if isinstance(picked, (list, tuple)) else picked
        try:
            if wav:
                target, note = fishspeech.import_recording(path)
            else:
                note = fishspeech.import_words(path)
                current = fishspeech.VOICE_SAMPLE
                target = os.path.join(fishspeech.voice_folder(), "sample.wav")
                if current and os.path.isfile(current) and \
                        os.path.abspath(current) != os.path.abspath(target):
                    fishspeech.import_recording(current)  # keep the pair together
                elif not os.path.isfile(target):
                    target = None                         # no recording yet
        except ValueError as error:
            return {"error": str(error), "status": fishspeech.sample_status(),
                    "path": fishspeech.VOICE_SAMPLE}
        if target and fishspeech.VOICE_SAMPLE != target:
            settings.change_setting("fish_voice_sample", target)   # reloads Fish too
        else:
            self.core.use_new_voice()
        log.info("Voice sample: imported a %s", "recording" if wav else "transcript")
        return {"note": note, "status": fishspeech.sample_status(),
                "path": fishspeech.VOICE_SAMPLE}

    # ---------- widgets (see jarvis/widgets.py) ----------

    def api_widgets(self, _):
        """The widgets that are open, for when the page (re)loads."""
        from jarvis import widgets
        if not self._widgets_started:
            self._widgets_started = True
            widgets.open_defaults()
        return widgets.open_now()

    def api_widget_open(self, body):
        """The dock's buttons open built-in widgets (the page hears it as an event)."""
        from jarvis import widgets
        widget_id = str(body.get("id", ""))
        if widget_id not in widgets.BUILT_IN:
            return {"error": "Unknown widget."}
        return {"result": widgets.show(widget_id)}

    def api_widget_close(self, body):
        from jarvis import widgets
        return {"result": widgets.close(str(body.get("id", "")))}

    def api_widget_boxes(self, body):
        """The page says where its widgets are; it hears back where the app widgets
        are, so both kinds can snap to each other."""
        from jarvis import widgets
        if "page" in body:
            widgets.set_boxes(body.get("page"), body.get("size"))
        return widgets.boxes("app")

    def api_system(self, _):
        import psutil
        battery = psutil.sensors_battery()
        return {"cpu": psutil.cpu_percent(interval=None),
                "memory": psutil.virtual_memory().percent,
                "disk": psutil.disk_usage("C:/").percent,
                "battery": round(battery.percent) if battery else None,
                "charging": bool(battery and battery.power_plugged)}

    def api_timers(self, _):
        from jarvis import tools
        return [{"label": t["label"], "ends_at": t["ends_at"]}
                for t in tools._load_timers()]

    def api_media(self, body):
        from jarvis import tools
        action = body.get("action")
        if action in ("play_pause", "next", "previous", "stop"):
            return {"result": tools.media(action)}
        if action in ("up", "down", "mute"):
            return {"result": tools.volume(action)}
        return {"error": "Unknown media action."}

    def api_notes(self, body):
        """Read the notepad, or save it when the page sends text."""
        from jarvis import widgets
        if "text" in body:
            widgets.save_notes(body["text"])
            return {"ok": True}
        return {"text": widgets.read_notes()}

    def api_memory_graph(self, _):
        """Every memory and link, once, for the constellation face (changes then
        arrive as "memory" events)."""
        from jarvis import memory
        return memory.graph()

    def api_download_gemma(self, body):
        """Download the chosen local model through Ollama, reporting progress as events."""
        model = _model_name(body.get("model") or gemma.MODEL)
        if not model:
            return {"error": "That isn't an Ollama model name (e.g. gemma4:12b)."}

        def pull():
            busy = f"downloading {model}"
            self.core.BACKGROUND.add(busy)                   # so closing asks first
            try:
                with requests.post("http://localhost:11434/api/pull", stream=True,
                                   timeout=None, json={"model": model}) as r:
                    for line in r.iter_lines():
                        if line:
                            step = json.loads(line)
                            if step.get("error"):         # e.g. no such model
                                raise RuntimeError(step["error"])
                            self.send("download", {"model": model,
                                                   "status": step.get("status", ""),
                                                   "done": step.get("completed", 0),
                                                   "total": step.get("total", 0)})
                self.send("download", {"model": model, "status": "success", "done": 1,
                                       "total": 1})
            except Exception as error:
                log.warning("Downloading %s failed: %s", model, error)
                self.send("download", {"model": model, "status": f"error: {error}",
                                       "done": 0, "total": 0})
            finally:
                self.core.BACKGROUND.discard(busy)
        threading.Thread(target=pull, name="gemma-download", daemon=True).start()
        return {"ok": True}

    # ---------- the web server ----------

    def start(self):
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _host_ok(self):
                return self.headers.get("Host", "") == f"127.0.0.1:{server.port}"

            def _send(self, status, body=b"", kind="application/json"):
                self.send_response(status)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if not self._host_ok():
                    return self._send(403)
                path = self.path.split("?")[0]
                if path == "/events":
                    if f"token={server.token}" not in self.path:
                        return self._send(403)
                    return self._events()
                if path == "/":
                    path = "/index.html"
                if path.startswith("/face/"):       # the (temporary) orb, if present
                    rel = path[len("/face/"):]
                    if rel not in ("orb.js", "lib/three.module.min.js",
                                   "lib/three.core.min.js"):
                        return self._send(404)
                    file = os.path.join(ORB_DIR, *rel.split("/"))
                else:
                    file = os.path.normpath(os.path.join(UI_DIR, path.lstrip("/")))
                    if not file.startswith(UI_DIR):
                        return self._send(404)
                if not os.path.isfile(file):
                    return self._send(404)
                with open(file, "rb") as f:
                    body = f.read()
                if file.endswith("index.html"):
                    body = body.replace(b"{{TOKEN}}", server.token.encode())
                self._send(200, body, TYPES.get(os.path.splitext(file)[1], "text/plain"))

            def do_POST(self):
                if not self._host_ok() or self.headers.get("X-Jarvis-Token") != server.token:
                    return self._send(403)
                action = self.path.strip("/").split("/")[-1]
                handler = getattr(server, f"api_{action}", None)
                if not self.path.startswith("/api/") or handler is None:
                    return self._send(404)
                try:
                    length = int(self.headers.get("Content-Length", 0))
                    body = json.loads(self.rfile.read(length) or b"{}")
                    result = handler(body)
                except Exception as error:
                    log.exception("App window request %s failed", action)
                    result = {"error": str(error)}
                self._send(200, json.dumps(result).encode())

            def _events(self):
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                q = queue.Queue(maxsize=500)
                for event, value in (("status", server.status), ("state", face.current)):
                    q.put(f"data: {json.dumps({'type': event, 'value': value})}\n\n".encode())
                with server.lock:
                    server.clients.append(q)
                try:
                    while True:
                        try:
                            self.wfile.write(q.get(timeout=15))
                        except queue.Empty:
                            self.wfile.write(b": keep-alive\n\n")
                        self.wfile.flush()
                except OSError:
                    pass
                finally:
                    with server.lock:
                        server.clients.remove(q)

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.http.server_address[1]
        threading.Thread(target=self.http.serve_forever, name="app-server", daemon=True).start()
        return f"http://127.0.0.1:{self.port}/"
