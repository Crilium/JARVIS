"""
Fish Speech: an optional voice engine that speaks in a voice cloned from a short
sample (setting voice_engine = fish).

Fish Speech is installed separately (its own folder with its own Python, setting
fish_speech_folder) and runs as a background server on this PC. JARVIS gives it
the user's chosen voice sample once (setting fish_voice_sample: a .wav with the
words spoken in a .txt or .lab file of the same name), then sends one sentence at
a time.

It needs a graphics card with room to spare (about 4.5 GB free). If there isn't
room, it isn't installed, or it runs out of memory, JARVIS speaks with Kokoro
instead, so he never goes silent. It loads in the background; until it's ready
Kokoro speaks.
"""

import hashlib
import os
import shutil
import socket
import subprocess
import tempfile
import threading
import time

import requests

from . import profile
from .log import log

FOLDER = ""                # setting fish_speech_folder, e.g. C:\FishSpeech
VOICE_SAMPLE = ""          # setting fish_voice_sample: a .wav (+ .txt/.lab transcript)
MODEL = "fish-speech-1.5"  # the checkpoints/<MODEL> folder inside FOLDER
NEEDS_FREE_MB = 4500       # graphics memory Fish needs; less than this -> Kokoro
COMPILE = False            # setting fish_compile: faster after a slow first start (needs triton)
START_TIMEOUT = 240        # seconds to wait for the model to load
COMPILE_TIMEOUT = 900      # the same when compiling: the very first compile takes minutes
MAX_RESTARTS = 3           # after this many failures in one session, stay on Kokoro
SEED = 1234                # same seed every time: the voice stays consistent
REFERENCE_ID = "jarvis_voice"


class FishError(Exception):
    pass


def free_graphics_mb():
    """Free memory on the graphics card in MB, or None if there's no NVIDIA card."""
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        return max(int(line) for line in out.split() if line.strip().isdigit())
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def _python():
    return os.path.join(FOLDER, ".venv", "Scripts", "python.exe")


def _checkpoints():
    return os.path.join(FOLDER, "checkpoints", MODEL)


def why_unavailable():
    """None if Fish Speech can be started, else a short reason."""
    if not FOLDER:
        return "no Fish Speech folder set (setting fish_speech_folder)"
    if not os.path.exists(_python()):
        return f"Fish Speech isn't installed in {FOLDER}"
    if not os.path.isdir(_checkpoints()):
        return f"the {MODEL} model isn't downloaded into {FOLDER}\\checkpoints"
    if not VOICE_SAMPLE or not os.path.isfile(VOICE_SAMPLE):
        return "no voice sample chosen (setting fish_voice_sample)"
    if not _transcript_file():
        return "the voice sample needs its words in a .txt or .lab file of the same name"
    return None


def _transcript_file():
    base = os.path.splitext(VOICE_SAMPLE)[0]
    for ext in (".lab", ".txt"):
        if os.path.isfile(base + ext):
            return base + ext
    return None


def voice_folder():
    """Where imported voice files are kept (the recording and its words side by
    side, with the same name, as Fish Speech needs)."""
    return os.path.join(profile.DATA_DIR, "voice")


def import_recording(path):
    """Copy a chosen .wav into JARVIS's voice folder and use it as the voice
    sample. Returns a short note for the user. Raises ValueError if unusable."""
    import wave
    try:
        with wave.open(path) as w:
            seconds = w.getnframes() / w.getframerate()
    except (wave.Error, EOFError, OSError):
        raise ValueError("That isn't a .wav recording JARVIS can read. In Sound "
                         "Recorder, set the recording format to WAV and record again.")
    os.makedirs(voice_folder(), exist_ok=True)
    target = os.path.join(voice_folder(), "sample.wav")
    if os.path.abspath(path) != os.path.abspath(target):
        shutil.copyfile(path, target)
    if seconds < 5:
        note = f"Recording added ({seconds:.0f} s). It's short: 10 to 30 seconds copies the voice better."
    elif seconds > 40:
        note = f"Recording added ({seconds:.0f} s). It's long: 10 to 30 seconds works best."
    else:
        note = f"Recording added ({seconds:.0f} s)."
    return target, note


def import_words(path):
    """Copy a chosen .txt (the words spoken in the recording) next to the
    imported recording. Returns a short note. Raises ValueError if unusable."""
    with open(path, "rb") as f:
        raw = f.read(20000)
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):          # Notepad's "UTF-16"
        text = raw.decode("utf-16", errors="replace")
    else:
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("cp1252", errors="replace")   # Notepad's "ANSI"
    words = " ".join(text.split())
    if not words:
        raise ValueError("That text file is empty: it needs the words you said in the recording.")
    if len(words) > 1500:
        raise ValueError("That text file is too long for a 10 to 30 second recording. "
                         "It should hold only the words you said.")
    os.makedirs(voice_folder(), exist_ok=True)
    base = os.path.join(voice_folder(), "sample")
    if os.path.exists(base + ".lab"):
        os.remove(base + ".lab")              # .lab would be read before .txt
    with open(base + ".txt", "w", encoding="utf-8") as f:
        f.write(words)
    return f'Words added: "{words[:60]}{"..." if len(words) > 60 else ""}"'


def sample_status():
    """What the settings screen shows under the voice sample."""
    recording = bool(VOICE_SAMPLE) and os.path.isfile(VOICE_SAMPLE)
    words = recording and _transcript_file() is not None
    if recording and words:
        return "Voice sample ready: recording and words."
    if recording:
        return "Recording added. Now add the words you said (.txt)."
    return "No voice sample yet. Add a .wav recording and a .txt of its words."


def register_voice():
    """Copy the voice sample into Fish Speech's references folder (only when it
    changed), so the server encodes it once and reuses it."""
    folder = os.path.join(FOLDER, "references", REFERENCE_ID)
    digest = hashlib.sha1()
    for path in (VOICE_SAMPLE, _transcript_file()):    # new words count as a change too
        with open(path, "rb") as f:
            digest.update(f.read())
    digest = digest.hexdigest()
    stamp = os.path.join(folder, "sample.sha1")
    if os.path.exists(stamp) and open(stamp).read() == digest:
        return
    shutil.rmtree(folder, ignore_errors=True)
    os.makedirs(folder)
    shutil.copyfile(VOICE_SAMPLE, os.path.join(folder, "sample" + os.path.splitext(VOICE_SAMPLE)[1]))
    with open(_transcript_file(), encoding="utf-8") as f:
        words = " ".join(f.read().split())
    with open(os.path.join(folder, "sample.lab"), "w", encoding="utf-8") as f:
        f.write(words)
    with open(stamp, "w") as f:
        f.write(digest)


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class FishServer:
    """The Fish Speech API server (tools.api_server), run in the background."""

    def __init__(self):
        self.proc = None
        self.url = None
        self.ready = threading.Event()
        self.broken = None             # why it can't be used (then Kokoro speaks)
        self.lock = threading.Lock()   # one sentence at a time
        self.start_lock = threading.Lock()
        self.counter = 0
        self.failures = 0
        self.starting = False
        self.again = False             # restart once the current load ends
        self.out_dir = os.path.join(tempfile.gettempdir(), "jarvis_fish")
        os.makedirs(self.out_dir, exist_ok=True)

    def start_in_background(self):
        """Start loading (once: does nothing if it's running or already loading)."""
        with self.start_lock:
            if self.starting or (self.proc and self.proc.poll() is None):
                return
            self.starting = True
            self.broken = None
        threading.Thread(target=self._start_safely, name="fish-start", daemon=True).start()

    def restart(self):
        """Load again (e.g. with a new voice sample), even if it's loading now."""
        with self.start_lock:
            self.again = self.starting      # the current load restarts when it ends
            self.failures = 0
        self.stop()
        if not self.again:
            self.start_in_background()

    def _start_safely(self):
        from . import face
        face.note("Loading the Fish voice (Kokoro speaks until it's ready)")
        try:
            self.start()
            face.note("Fish voice ready")
        except Exception as error:
            if not self.again:
                self.broken = str(error)
                log.warning("Fish Speech not used: %s", error)
                face.note(f"Fish voice not used: {error}")
        finally:
            with self.start_lock:
                self.starting = False
                again, self.again = self.again, False
            if again:
                self.start_in_background()

    def start(self):
        """Start the server, wait for the model to load, and warm it up."""
        why = why_unavailable()
        if why:
            raise FishError(why)
        free = free_graphics_mb()
        if free is None or free < NEEDS_FREE_MB:
            raise FishError(f"not enough free graphics memory ({free or 0} MB; "
                            f"needs about {NEEDS_FREE_MB} MB)")
        register_voice()
        port = _free_port()
        self.url = f"http://127.0.0.1:{port}"
        command = [_python(), "-m", "tools.api_server", "--listen", f"127.0.0.1:{port}",
                   "--llama-checkpoint-path", _checkpoints(),
                   "--decoder-checkpoint-path", os.path.join(
                       _checkpoints(), "firefly-gan-vq-fsq-8x1024-21hz-generator.pth"),
                   "--decoder-config-name", "firefly_gan_vq", "--half"]
        if COMPILE:
            command.append("--compile")
        env = {**os.environ, "PYTORCH_CUDA_ALLOC_CONF": "expandable_segments:True",
               # keep the compiled model between starts (otherwise ~40 s every start)
               "TORCHINDUCTOR_FX_GRAPH_CACHE": "1",
               "TORCHINDUCTOR_CACHE_DIR": profile.data_file("fish_compile_cache")}
        logfile = open(profile.data_file("fish_speech.log"), "ab")
        self.proc = subprocess.Popen(command, cwd=FOLDER, env=env, stdout=logfile,
                                     stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        started = time.time()
        timeout = COMPILE_TIMEOUT if COMPILE else START_TIMEOUT
        while time.time() - started < timeout:
            if self.proc.poll() is not None:
                raise FishError("the Fish Speech server stopped while loading "
                                "(see fish_speech.log in JARVIS's data folder)")
            try:
                if requests.get(self.url + "/v1/health", timeout=2).ok:
                    break
            except requests.exceptions.RequestException:
                pass
            time.sleep(1)
        else:
            self.stop()
            raise FishError("Fish Speech took too long to load")
        took = time.time()
        self._request("Ready.")            # the first sentence is always slow: do it now
        log.info("Fish Speech ready in %.0fs (warm-up %.1fs)", time.time() - started,
                 time.time() - took)
        self.ready.set()

    def _request(self, text):
        response = requests.post(self.url + "/v1/tts", timeout=90, json={
            "text": text, "reference_id": REFERENCE_ID, "use_memory_cache": "on",
            "format": "wav", "normalize": True, "seed": SEED, "chunk_length": 200})
        if not response.ok:
            raise FishError(f"Fish Speech error {response.status_code}: {response.text[:200]}")
        return response.content

    def synthesize(self, text):
        """One sentence to a .wav file. On running out of graphics memory (or a
        crash) the server restarts in the background and this raises, so the
        sentence is spoken by Kokoro instead."""
        if not self.ready.is_set():
            raise FishError(self.broken or "Fish Speech is still loading")
        with self.lock:
            started = time.time()
            try:
                audio = self._request(text)
            except (FishError, requests.exceptions.RequestException) as error:
                self.ready.clear()
                out_of_memory = "out of memory" in str(error).lower()
                log.warning("Fish Speech failed (%s); restarting it, Kokoro speaks meanwhile",
                            "out of graphics memory" if out_of_memory else error)
                self.stop()
                self.failures += 1
                if self.failures < MAX_RESTARTS:
                    self.start_in_background()
                else:
                    self.broken = f"failed {self.failures} times; using Kokoro"
                raise FishError(str(error)) from error
            self.counter += 1
            path = os.path.join(self.out_dir, f"say_{self.counter % 50}.wav")
            with open(path, "wb") as f:
                f.write(audio)
            log.info("Fish Speech: %.2fs for %d characters", time.time() - started, len(text))
            return path

    def stop(self):
        self.ready.clear()
        if self.proc and self.proc.poll() is None:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(self.proc.pid)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.proc = None
