"""
The JARVIS phone app's server: talk to JARVIS from your Android phone.

The phone opens a web page served from this PC (mobile/ui) and installs it on its
home screen. The page can: chat by text, hold a button to talk (push-to-talk),
play JARVIS's replies aloud, answer his Yes/No questions, and read and edit your
notes. Behind the page is a small, versioned JSON API (/api/v1/..., written up in
docs/PHONE_API.md) so a native Kotlin app can use the very same server later.

How a request travels: the phone sends text (or a recording, which Whisper turns
into text here) -> it is put on JARVIS's events queue as ("mobile", text) ->
main.mobile_request() answers it with the normal brain, tools and permission
checks -> the reply is handed back to the phone. Nothing is spoken on the PC.

Safety:
- The server only listens on 127.0.0.1. It is NEVER opened to the network
  directly. The phone reaches it through Tailscale Serve, which adds HTTPS (needed
  for the microphone) and only lets devices on your own Tailscale network in.
  Tailscale Funnel (public internet) is refused: such requests are rejected.
- Only requests addressed to localhost or to a *.ts.net name are answered, which
  stops a web page from reaching the server by a DNS-rebinding trick.
- Everything except the page's own files needs a login token. A token is given
  in exchange for the password; wrong passwords are slowed down and then locked
  out. The password is only kept as a salted scrypt hash in Windows Credential
  Manager, and tokens only as hashes in phone_app.json. Neither can be changed by
  talking to JARVIS.
- It's off until you set a password (extras/set_phone_app.py) and switch on the
  phone_app setting.
- Replies pass through redact.py, so passwords and keys are never sent.
"""

import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import profile, redact
from .log import log

ENABLED = False             # setting phone_app (also needs a password to be set)
PORT = 8787                 # the usual port, on 127.0.0.1; Tailscale Serve forwards to it
CONFIG_FILE = "phone_app_config.json"   # holds the port if 8787 was taken (set by the setup)
API_VERSION = 1
UI_DIR = os.path.join(profile.CODE_DIR, "mobile", "ui")

TOKEN_DAYS = 30             # how long a phone stays signed in
MIN_PASSWORD = 10
MAX_FAILED_LOGINS = 5       # then locked out for LOCKOUT_SECONDS, doubling each time
LOCKOUT_SECONDS = 60
MAX_LOCKOUT = 3600
ANSWER_SECONDS = 600        # how long a question waits for your answer (then it's a no)
MAX_JSON = 300_000          # bytes in a request body (notes included)
MAX_AUDIO = 4_000_000       # bytes in a recording (about two minutes of speech)
MAX_SPEECH_CHARS = 1500     # longer replies are not read aloud
HISTORY = 200               # events kept so a reconnecting phone catches up
KEEP_CLIPS = 12             # spoken replies kept ready for playback
SPEECH_FIRST_CHARS = 120    # the first spoken piece is short, so the voice starts sooner
SPEECH_PART_CHARS = 220     # later pieces hold about this many characters of whole sentences
SPEECH_WAIT = 90            # seconds the phone may wait for one spoken piece
SPEECH_AUTO_SECONDS = 600   # after the phone asks for a voice, new replies are prepared at once

KEYRING_SERVICE = "JARVIS"
PASSWORD_KEY = "phone-app-password"
TOKEN_FILE = "phone_app.json"

# What the page may fetch without a token: its own (secret-free) files.
STATIC_TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript",
                ".css": "text/css", ".png": "image/png", ".svg": "image/svg+xml",
                ".webmanifest": "application/manifest+json", ".ico": "image/x-icon"}
CONTENT_SECURITY = ("default-src 'self'; script-src 'self'; style-src 'self'; "
                    "img-src 'self' data:; media-src 'self' blob:; connect-src 'self'; "
                    "worker-src 'self'; frame-ancestors 'none'; base-uri 'none'")

_core = None                # the main module (JARVIS), given to start()
_server = None
_lock = threading.RLock()


# ==========================================
# PASSWORD AND LOGIN TOKENS
# ==========================================

def _secret(name):
    try:
        import keyring
        return keyring.get_password(KEYRING_SERVICE, name) or ""
    except Exception:
        return ""


def _save_secret(name, value):
    import keyring
    keyring.set_password(KEYRING_SERVICE, name, value)


def port():
    """The port the server uses: the one the setup chose, else the usual 8787."""
    try:
        with open(profile.data_file(CONFIG_FILE), encoding="utf-8") as f:
            chosen = int(json.load(f).get("port", 0))
    except (OSError, ValueError, TypeError, AttributeError):
        chosen = 0
    return chosen if 1024 <= chosen <= 65535 else PORT


def set_port(number):
    """Remember a different port (the setup does this if 8787 is already in use)."""
    number = int(number)
    if not 1024 <= number <= 65535:
        raise ValueError("The port must be between 1024 and 65535.")
    with open(profile.data_file(CONFIG_FILE), "w", encoding="utf-8") as f:
        json.dump({"port": number}, f)


def _hash_password(password, salt=None):
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2 ** 14, r=8, p=1, dklen=32)
    return f"scrypt${salt.hex()}${digest.hex()}"


def set_password(password):
    """Save a new password (as a salted hash). Phones already signed in stay signed
    in; run revoke_all() as well if the old password may be known to someone."""
    if len(password) < MIN_PASSWORD:
        raise ValueError(f"The password must be at least {MIN_PASSWORD} characters.")
    _save_secret(PASSWORD_KEY, _hash_password(password))


def password_ok(password):
    kind, _, rest = _secret(PASSWORD_KEY).partition("$")
    salt, _, expected = rest.partition("$")
    if kind != "scrypt" or not salt or not expected:
        return False
    try:
        actual = _hash_password(password, bytes.fromhex(salt)).rsplit("$", 1)[1]
    except ValueError:
        return False
    return hmac.compare_digest(actual, expected)


def is_set_up():
    return bool(_secret(PASSWORD_KEY))


def ready():
    """Switched on, set up, and the server is running."""
    return ENABLED and is_set_up() and _server is not None


def _token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def _tokens():
    try:
        with open(profile.data_file(TOKEN_FILE), encoding="utf-8") as f:
            return json.load(f).get("tokens", {})
    except (OSError, ValueError):
        return {}


def _save_tokens(tokens):
    with open(profile.data_file(TOKEN_FILE), "w", encoding="utf-8") as f:
        json.dump({"tokens": tokens}, f, indent=1)


def new_token(device="phone"):
    """A fresh login token for one phone. Returns the token (shown once; only its
    hash is kept)."""
    token = secrets.token_urlsafe(32)
    with _lock:
        tokens = _tokens()
        tokens[_token_hash(token)] = {"device": re.sub(r"[^\w .\-]", "", str(device))[:40]
                                      or "phone", "created": time.time()}
        _save_tokens(tokens)
    return token


def token_ok(token):
    """True if this is a current login token."""
    if not token:
        return False
    entry = _tokens().get(_token_hash(token))
    return bool(entry) and time.time() - entry["created"] < TOKEN_DAYS * 86400


def drop_token(token):
    with _lock:
        tokens = _tokens()
        if tokens.pop(_token_hash(token), None) is not None:
            _save_tokens(tokens)


def revoke_all():
    """Sign every phone out."""
    with _lock:
        _save_tokens({})


def devices():
    """The phones signed in: [{device, created}], for the setup script."""
    return [{"device": v.get("device", "phone"), "created": v.get("created", 0)}
            for v in _tokens().values()]


class LoginGuard:
    """Slows down password guessing: after MAX_FAILED_LOGINS wrong tries in a row,
    logins are refused for a while, and the wait doubles each time. It's one lock
    for everyone, because every request arrives from Tailscale on this PC."""

    def __init__(self):
        self.failures = 0
        self.rounds = 0
        self.until = 0.0

    def wait(self, now=None):
        """Seconds left before another try is allowed (0 = go ahead)."""
        return max(0, int(self.until - (now or time.time()) + 0.999))

    def failed(self, now=None):
        self.failures += 1
        if self.failures >= MAX_FAILED_LOGINS:
            self.failures = 0
            self.until = (now or time.time()) + min(MAX_LOCKOUT,
                                                    LOCKOUT_SECONDS * 2 ** self.rounds)
            self.rounds += 1

    def succeeded(self):
        self.failures = self.rounds = 0
        self.until = 0.0


_guard = LoginGuard()


# ==========================================
# WHAT THE PHONE SEES: AN EVENT LOG
# ==========================================
# Every message, reply and question is added to a numbered log. The phone reads it
# as a live stream, and after a dropped connection asks for "everything after N".

_events = []                          # [(number, type, data)]
_next_number = 1
_changed = threading.Condition()
_state = "idle"                       # idle / thinking / (offline when not running)
_pending = {"id": None, "yesno": True}
_answers = {}                         # question id -> text, once answered
_clips = {}                           # reply id -> (audio bytes, type), a whole reply in one go
_ids = iter(range(1, 10 ** 9))
_partial = {"text": "", "number": 0}  # the reply JARVIS is writing right now (shown growing)
_queued_at = []                       # when each waiting request was sent (for the timing log)
_timing = {}                          # the request being answered: sent / picked_up / first_words
_speech = {}                          # reply id -> {"parts": [...], "clips": [...], "error": ""}
_speech_cond = threading.Condition()
_speech_wanted = 0.0                  # when the phone last asked for a spoken reply


def _publish(kind, data):
    global _next_number
    with _changed:
        number = _next_number
        _next_number += 1
        _events.append((number, kind, data))
        del _events[:-HISTORY]
        _changed.notify_all()
    return number


def _events_after(number, wait=15):
    """Events with a higher number than `number`; waits up to `wait` seconds."""
    with _changed:
        if not any(n > number for n, _, _ in _events):
            _changed.wait(wait)
        return [(n, k, d) for n, k, d in _events if n > number]


def _updates_after(number, partial_seen, wait=15):
    """(events with a higher number than `number`, the reply-in-progress if it changed
    since `partial_seen` else None). Waits up to `wait` seconds for either."""
    with _changed:
        def fresh():
            return _partial["number"] != partial_seen or any(n > number for n, _, _ in _events)
        if not fresh():
            _changed.wait(wait)
        changed = (_partial["number"], _partial["text"]) if _partial["number"] != partial_seen \
            else None
        return [(n, k, d) for n, k, d in _events if n > number], changed


def _clean(text):
    """What may be shown on the phone: no mood tags, the user's preferred name for
    themselves, and no secrets."""
    try:
        from . import voice
        text = voice.strip_emotions(text)
    except Exception:
        text = re.sub(r"\[\s*[a-z]+\s*\]\s*", "", str(text), flags=re.I)
    return redact.strip(profile.personalize(text)).strip()


def reply(text):
    """JARVIS says something to the phone. Returns the reply's id. Its spoken version
    is made when the phone asks for it, or at once if the phone has been using voice."""
    text = _clean(text)
    if not text:
        return None
    reply_id = next(_ids)
    _publish("reply", {"id": reply_id, "text": text, "time": time.time()})
    if time.time() - _speech_wanted < SPEECH_AUTO_SECONDS and len(text) <= MAX_SPEECH_CHARS:
        _start_speech(reply_id, text)
    return reply_id


def stream_text(text):
    """The reply so far, while JARVIS is still writing it: the phone shows it growing.
    The word being written is held back until it's finished, so half a password or key
    is never shown; the finished reply replaces this text."""
    whole_words = re.match(r"(.*\s)\S*$", text, re.S)
    cleaned = _clean(whole_words.group(1) if whole_words else "")
    with _changed:
        if cleaned == _partial["text"]:
            return
        _partial["text"] = cleaned
        _partial["number"] += 1
        if cleaned and _timing and "first_words" not in _timing:
            _timing["first_words"] = time.time()
        _changed.notify_all()


def stream_end():
    """JARVIS has finished writing (the phone drops the growing text)."""
    with _changed:
        if _partial["text"]:
            _partial["text"] = ""
            _partial["number"] += 1
            _changed.notify_all()


def state(name):
    """JARVIS is "thinking" or "idle" (the phone shows it). Each request's timing goes
    to the log, so a slow one can be traced to its cause."""
    global _state, _timing
    if name == _state:
        return
    _state = name
    now = time.time()
    if name == "thinking":
        _timing = {"sent": _queued_at.pop(0) if _queued_at else now, "picked_up": now}
    elif name == "idle" and _timing:
        t, _timing = _timing, {}
        first = (f"{t['first_words'] - t['picked_up']:.1f}s" if "first_words" in t
                 else "no words streamed")
        log.info("Phone app timing: JARVIS picked the request up after %.1fs, first words "
                 "after %s, finished after %.1fs", t["picked_up"] - t["sent"], first,
                 now - t["picked_up"])
    _publish("state", {"value": name})


def ask(question, hint="", timeout=ANSWER_SECONDS):
    """Ask the phone a question and wait for the answer ("" if none in time).
    A "(yes/no)" hint shows Yes and No buttons."""
    question_id = next(_ids)
    yesno = "yes/no" in hint.lower()
    with _lock:
        _pending.update(id=question_id, yesno=yesno, text=_clean(question))
    _publish("question", {"id": question_id, "text": _clean(question), "yesno": yesno})
    deadline = time.time() + timeout
    try:
        while time.time() < deadline:
            with _changed:
                if question_id in _answers:
                    return _answers.pop(question_id)
                _changed.wait(1)
        reply("(No answer, so I took that as a no.)")
        return ""
    finally:
        with _lock:
            _pending.update(id=None)
        _answers.pop(question_id, None)
        _publish("question_done", {"id": question_id})


def answer(question_id, text):
    """The phone's answer to the question being asked. False if it's no longer open."""
    with _changed:
        if _pending.get("id") is None or _pending["id"] != question_id:
            return False
        _answers[question_id] = str(text)[:500]
        _changed.notify_all()
    return True


def split_for_speech(text, first=SPEECH_FIRST_CHARS, limit=SPEECH_PART_CHARS):
    """A reply cut into pieces of whole sentences (the first one short), so the first
    piece can be spoken while the rest are still being made."""
    parts, current = [], ""
    for sentence in re.split(r"(?<=[.!?])\s+", text.strip()):
        while len(sentence) > limit * 1.5:           # a very long sentence: cut at a comma/space
            cut = max(sentence.rfind(", ", 0, limit), sentence.rfind(" ", 0, limit))
            cut = cut + 1 if cut > 0 else limit
            if current:
                parts.append(current)
                current = ""
            parts.append(sentence[:cut].strip())
            sentence = sentence[cut:].strip()
        if current and len(current) + 1 + len(sentence) > (first if not parts else limit):
            parts.append(current)
            current = sentence
        else:
            current = f"{current} {sentence}".strip()
    if current:
        parts.append(current)
    return [part for part in parts if part]


def _reply_text(reply_id):
    for _, kind, data in list(_events):
        if kind == "reply" and data["id"] == reply_id:
            return data["text"]
    raise KeyError(reply_id)


def _start_speech(reply_id, text):
    """Begin making the spoken version of a reply, one piece at a time, in the background."""
    with _speech_cond:
        if reply_id in _speech:
            return _speech[reply_id]
        job = _speech[reply_id] = {"parts": split_for_speech(text), "clips": [], "error": ""}
        while len(_speech) > KEEP_CLIPS:
            _speech.pop(next(iter(_speech)))
    threading.Thread(target=_make_speech, args=(job,), name="phone-voice", daemon=True).start()
    return job


def _make_speech(job):
    from . import voice
    for number, text in enumerate(job["parts"], 1):
        began = time.time()
        try:
            clip = voice.synthesize_for_phone(text)
        except Exception as error:
            log.warning("Phone app: couldn't make speech: %s", error)
            with _speech_cond:
                job["error"] = "JARVIS's voice isn't available right now."
                _speech_cond.notify_all()
            return
        with _speech_cond:
            job["clips"].append(clip)
            _speech_cond.notify_all()
        log.info("Phone app timing: voice piece %d of %d ready in %.1fs", number,
                 len(job["parts"]), time.time() - began)


def speech_part(reply_id, number, wait=SPEECH_WAIT):
    """(audio bytes, file type, how many pieces there are) for one piece of a spoken
    reply. Waits for it if it's still being made."""
    global _speech_wanted
    _speech_wanted = time.time()
    job = _speech.get(reply_id)
    if job is None:
        text = _reply_text(reply_id)
        if len(text) > MAX_SPEECH_CHARS:
            raise ValueError("That reply is too long to read aloud.")
        job = _start_speech(reply_id, text)
    if not 0 <= number < len(job["parts"]):
        raise KeyError(number)
    deadline = time.time() + wait
    with _speech_cond:
        while len(job["clips"]) <= number:
            if job["error"]:
                raise RuntimeError(job["error"])
            left = deadline - time.time()
            if left <= 0:
                raise RuntimeError("The voice took too long.")
            _speech_cond.wait(left)
        audio, extension = job["clips"][number]
    return audio, extension, len(job["parts"])


def speech_for(reply_id):
    """(audio bytes, file type) for a reply, made on request and kept for a while."""
    if reply_id in _clips:
        return _clips[reply_id]
    text = next((d["text"] for _, k, d in _events if k == "reply" and d["id"] == reply_id),
                None)
    if text is None:
        raise KeyError(reply_id)
    if len(text) > MAX_SPEECH_CHARS:
        raise ValueError("That reply is too long to read aloud.")
    from . import voice
    clip = voice.synthesize_for_phone(text)
    _clips[reply_id] = clip
    while len(_clips) > KEEP_CLIPS:
        _clips.pop(next(iter(_clips)))
    return clip


# ==========================================
# NOTES
# ==========================================

def _version(text):
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def read_notes():
    from . import widgets
    text = widgets.read_notes()
    return {"text": text, "version": _version(text)}


def save_notes(text, version):
    """Save the notes if nobody changed them since the phone read them. Returns the
    new {text, version}, or None if the notes changed meanwhile."""
    from . import widgets
    with _lock:
        if _version(widgets.read_notes()) != version:
            return None
        widgets.save_notes(text)
        text = widgets.read_notes()
    try:
        from . import face
        face._send("widget", {"action": "refresh", "id": "notes"})   # the PC's widget too
    except Exception:
        pass
    return {"text": text, "version": _version(text)}


# ==========================================
# THE WEB SERVER
# ==========================================

def host_allowed(host):
    """Only localhost and your own Tailscale name may be used to reach the server."""
    name = re.sub(r":\d+$", "", (host or "").strip().lower())
    return name in ("localhost", "127.0.0.1") or (
        name.endswith(".ts.net") and re.fullmatch(r"[a-z0-9.\-]+", name) is not None)


class PhoneHTTPServer(ThreadingHTTPServer):
    daemon_threads = True            # open streams must never stop JARVIS from closing
    block_on_close = False


class Handler(BaseHTTPRequestHandler):
    server_version = "JARVIS"
    sys_version = ""

    def log_message(self, *args):
        pass

    # -- plumbing --

    def _send(self, status, body=b"", kind="application/json", extra=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        if kind.startswith("text/html"):
            self.send_header("Content-Security-Policy", CONTENT_SECURITY)
        for name, value in (extra or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def _error(self, status, message, **more):
        self._send(status, {"error": message, **more})

    def _gate(self):
        """The checks every request passes. True if it may go on."""
        if "Tailscale-Funnel-Request" in self.headers:       # from the public internet
            self._send(403)
            return False
        if not host_allowed(self.headers.get("Host")):
            self._send(403)
            return False
        origin = self.headers.get("Origin")
        if origin and re.sub(r"^https?://", "", origin) != self.headers.get("Host"):
            self._send(403)                                  # another site's page
            return False
        return True

    def _signed_in(self):
        header = self.headers.get("Authorization", "")
        token = header[7:] if header.startswith("Bearer ") else ""
        if token_ok(token):
            return token
        self._error(401, "Please sign in.")
        return None

    def _body(self, limit=MAX_JSON):
        length = int(self.headers.get("Content-Length") or 0)
        if length > limit:
            raise ValueError("That is too large.")
        return self.rfile.read(length)

    def _json(self):
        try:
            data = json.loads(self._body() or b"{}")
        except json.JSONDecodeError:
            raise ValueError("Expected JSON.")
        if not isinstance(data, dict):
            raise ValueError("Expected a JSON object.")
        return data

    # -- GET --

    def do_GET(self):
        if not self._gate():
            return
        path, _, query = self.path.partition("?")
        if not path.startswith("/api/"):
            return self._static(path)
        route = path[len("/api/v1/"):] if path.startswith("/api/v1/") else None
        if route == "health":
            return self._send(200, {"ok": True, "service": "jarvis", "api": API_VERSION})
        if route is None or not self._signed_in():
            return self._error(404, "Unknown request.") if route is None else None
        try:
            if route == "state":
                return self._send(200, self._state_info())
            if route == "events":
                return self._stream(query)
            if route == "notes":
                return self._send(200, read_notes())
            if route.startswith("speech/"):
                return self._speech(route[len("speech/"):], query)
        except Exception as error:
            log.exception("Phone app request failed")
            return self._error(500, str(error))
        self._error(404, "Unknown request.")

    def _state_info(self):
        return {"api": API_VERSION, "name": profile.NAME, "state": _state,
                "question": _pending.get("text") if _pending.get("id") else None,
                "ready": ready()}

    def _static(self, path):
        path = "/index.html" if path == "/" else path
        file = os.path.normpath(os.path.join(UI_DIR, path.lstrip("/")))
        ext = os.path.splitext(file)[1]
        if not file.startswith(UI_DIR + os.sep) or ext not in STATIC_TYPES \
                or not os.path.isfile(file):
            return self._send(404)
        with open(file, "rb") as f:
            self._send(200, f.read(), STATIC_TYPES[ext])

    def _speech(self, reply_id, query):
        """A reply read aloud: ?part=N gives one piece (X-Speech-Parts says how many, so the
        phone can start playing and fetch the next while it plays); without it, the whole reply."""
        part = re.search(r"part=(\d+)", query)
        extra = None
        try:
            if part:
                audio, ext, total = speech_part(int(reply_id), int(part.group(1)))
                extra = {"X-Speech-Parts": str(total)}
            else:
                audio, ext = speech_for(int(reply_id))
        except (KeyError, ValueError) as error:
            return self._error(404, str(error) or "No such reply.")
        except Exception as error:
            log.warning("Phone app: couldn't make speech: %s", error)
            return self._error(503, "JARVIS's voice isn't available right now.")
        self._send(200, audio, "audio/mpeg" if ext == ".mp3" else "audio/wav", extra)

    def _stream(self, query):
        """A live stream of events (Server-Sent Events), from the number given."""
        match = re.search(r"after=(\d+)", query)
        number = int(match.group(1)) if match else 0
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        try:
            self.wfile.write(f'data: {json.dumps({"type": "state", "value": _state})}\n\n'
                             .encode())
            wait, partial_seen = 0, -1     # what was missed is sent at once...
            while _server is not None:
                events, partial = _updates_after(number, partial_seen, wait)
                for n, kind, data in events:
                    number = n
                    self.wfile.write(f"id: {n}\ndata: {json.dumps({'type': kind, **data})}\n\n"
                                     .encode())
                if partial is not None:    # the reply being written (not kept in the log)
                    partial_seen = partial[0]
                    self.wfile.write(f"data: {json.dumps({'type': 'partial', 'text': partial[1]})}"
                                     "\n\n".encode())
                if wait == 0:              # ...then the phone is told it's up to date
                    self.wfile.write(b'data: {"type": "live"}\n\n')
                elif not events and partial is None:
                    self.wfile.write(b": keep-alive\n\n")
                self.wfile.flush()
                wait = 15
        except OSError:
            pass

    # -- POST / PUT --

    def do_POST(self):
        self._write()

    def do_PUT(self):
        self._write()

    def _write(self):
        if not self._gate():
            return
        if not self.path.startswith("/api/v1/"):
            return self._error(404, "Unknown request.")
        route = self.path[len("/api/v1/"):].split("?")[0]
        if route == "login":
            return self._login()
        token = self._signed_in()
        if not token:
            return
        try:
            if route == "logout":
                drop_token(token)
                return self._send(200, {"ok": True})
            if route == "chat":
                return self._chat(str(self._json().get("text", "")))
            if route == "voice":
                return self._voice()
            if route == "answer":
                data = self._json()
                text = "yes" if data.get("yes") is True else "no" if data.get("yes") is False \
                    else str(data.get("text", ""))
                return self._send(200, {"ok": answer(data.get("id"), text)})
            if route == "notes":
                data = self._json()
                saved = save_notes(str(data.get("text", ""))[:100_000], data.get("version"))
                if saved is None:
                    return self._error(409, "The notes changed on the PC.", **read_notes())
                return self._send(200, saved)
        except ValueError as error:
            return self._error(400, str(error))
        except Exception as error:
            log.exception("Phone app request failed")
            return self._error(500, str(error))
        self._error(404, "Unknown request.")

    def _login(self):
        try:
            data = self._json()
        except ValueError as error:
            return self._error(400, str(error))
        wait = _guard.wait()
        if wait:
            return self._error(429, f"Too many wrong passwords. Try again in {wait} seconds.",
                               retry_after=wait)
        if not is_set_up() or not password_ok(str(data.get("password", ""))):
            _guard.failed()
            log.warning("Phone app: wrong password")
            time.sleep(1)                                  # slows guessing a little more
            return self._error(401, "That password isn't right.")
        _guard.succeeded()
        log.info("Phone app: signed in (%s)", data.get("device", "phone"))
        self._send(200, {"token": new_token(data.get("device", "phone")),
                         "days": TOKEN_DAYS, "api": API_VERSION})

    def _enqueue(self, text, source):
        """Hand a request to JARVIS. Returns True if he's busy and it has to wait."""
        text = " ".join(text.split())
        if not text:
            raise ValueError("Nothing to send.")
        if len(text) > 4000:
            raise ValueError("That message is too long.")
        if not ready():
            raise ValueError("The phone app is switched off.")
        busy = _state != "idle"
        _queued_at.append(time.time())
        del _queued_at[:-20]
        _publish("user", {"id": next(_ids), "text": redact.strip(text), "source": source,
                          "time": time.time()})
        _core.events.put(("mobile", text))
        return busy

    def _chat(self, text):
        self._send(200, {"ok": True, "queued": self._enqueue(text, "typed")})

    def _voice(self):
        """A recording (WAV, 16 kHz, 16-bit, mono) -> text -> a normal request."""
        audio = self._body(MAX_AUDIO)
        began = time.time()
        try:
            from . import voice
            text = voice.transcribe_wav(audio)
            log.info("Phone app timing: understood a %.1fs recording in %.1fs",
                     max(0, len(audio) - 44) / 32000, time.time() - began)
        except ValueError as error:
            return self._error(400, str(error))
        except Exception as error:
            log.warning("Phone app: couldn't transcribe: %s", error)
            return self._error(503, "JARVIS couldn't understand the recording right now.")
        if not text:
            return self._send(200, {"ok": False, "text": "", "message": "I didn't catch that."})
        self._send(200, {"ok": True, "text": text, "queued": self._enqueue(text, "voice")})


# ==========================================
# START AND STOP
# ==========================================

def start(core):
    """Start the server (if switched on and set up). Safe to call again."""
    global _core, _server
    _core = core
    with _lock:
        if _server is not None or not ENABLED:
            return
        if not is_set_up():
            log.info("Phone app: no password set yet (run extras\\set_phone_app.py)")
            return
        try:
            _server = PhoneHTTPServer(("127.0.0.1", port()), Handler)   # this PC only
        except OSError as error:
            log.warning("Phone app: couldn't open port %s: %s (run extras\\set_phone_app.py to pick another)", port(), error)
            return
        threading.Thread(target=_server.serve_forever, name="phone-app",
                         daemon=True).start()
    log.info("Phone app: listening on 127.0.0.1:%s (reach it through Tailscale Serve)", port())


def stop():
    global _server
    with _lock:
        server, _server = _server, None
    if server:
        server.shutdown()
        server.server_close()
        with _changed:
            _changed.notify_all()
        log.info("Phone app: stopped")
