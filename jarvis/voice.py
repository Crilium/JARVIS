"""
JARVIS voice module: speaking (text-to-speech) and listening (speech-to-text).

Speaking:  "kokoro" = Kokoro, a natural British voice that runs on this PC (offline).
           "edge"   = Microsoft "Ryan" neural voice (natural, needs internet).
           "fish_online" / "elevenlabs" = paid online voices (see online_voice.py).
           If Kokoro fails, JARVIS falls back: edge -> the built-in Windows voice.
Listening: Vosk offline speech recognition through your microphone.
"""

import asyncio
import ctypes
import hashlib
import itertools
import json
import os
import queue
import re
import subprocess
import tempfile
import threading
import time
import winsound

from . import face, fishspeech, media, online_voice, profile
from .log import log


def _warn(message):
    """Tell the user about a problem with the voice or hearing, and log it."""
    print(message)
    log.warning(message.strip().strip("()"))

# ==========================================
# VOICE SETTINGS
# ==========================================

TTS_ENGINE = "kokoro"            # "kokoro" (natural, offline), "fish" (a cloned voice, see
                                 # fishspeech.py; Kokoro covers until it's ready), "edge"
                                 # (Ryan, online), or "fish_online" / "elevenlabs" (paid
                                 # online voices; Kokoro covers if they fail)

_HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # the JARVIS folder

# Kokoro (natural local voice). British men: bm_george, bm_lewis, bm_daniel, bm_fable
# (women: bf_emma, bf_alice, bf_isabella, bf_lily). Hear them all: python compare_kokoro.py
# Blend voices for a different tone, e.g. "bm_daniel:0.7+bm_george:0.3" (70% Daniel, 30% George).
# Daniel = crisp and brisk; George = lighter and more expressive. Together: a light, crisp RP
# butler-AI. For plain Daniel use "bm_daniel".
KOKORO_VOICE = "bm_daniel:0.6+bm_george:0.4"
# Intonation (rise and fall, rhythm) borrowed from other voices, while keeping the
# sound of KOKORO_VOICE. Daniel alone is quite monotone; this gives ~37% more
# expression. "" = off. More expressive but slightly American: "bm_fable:0.5+am_fenrir:0.5"
KOKORO_PROSODY = "bm_fable:0.5+bm_george:0.5"
KOKORO_SPEED = 1.08             # average pace. 1.0 = normal; lower = calmer, higher = brisker
KOKORO_MOOD_STRENGTH = 1.6      # how strongly moods change his delivery (1 = subtle,
                                 # 1.6 = clear, 2 = dramatic). His pitch never changes.
# Forced pitch reshaping after the voice is made (questions rising at the end).
# OFF: lifting the pitch afterwards made him sound strangled and crunchy, because
# Kokoro ends sentences in a low creak and raising a creak sounds harsh. Questions
# now get a natural, livelier melody from the voice model itself instead.
KOKORO_QUESTION_RISE = 0.0       # semitones to force a yes/no question up at the end (0 = off)
KOKORO_STATEMENT_FALL = 0.0      # semitones to force a statement down at the end (0 = off)
KOKORO_TEMPO_VARIETY = 0.04    # how much his pace varies sentence to sentence (0 = metronome,
                                 # 0.07 = natural, 0.12 = very lively). Short lines come out
                                 # quicker, questions and long explanations a touch slower.
KOKORO_EFFECT = 0.5              # "AI assistant" sheen: 0 = clean voice, 0.5 = subtle, 1 = strong
KOKORO_CLAUSE_PAUSE = 0.1      # seconds to pause at commas (Kokoro default 0.1)
KOKORO_SENTENCE_PAUSE = 0.25     # seconds to pause between sentences (default 0.25)
def _engine_python():
    """The Python that runs the voice and Whisper engines: the one running JARVIS
    when it has them installed (.venv, see requirements.txt), otherwise the older
    separate environment in kokoro/env."""
    import importlib.util
    import sys
    if importlib.util.find_spec("kokoro_onnx") and importlib.util.find_spec("faster_whisper"):
        return sys.executable
    return os.path.join(_HERE, "kokoro", "env", "Scripts", "python.exe")


KOKORO_PYTHON = _engine_python()
KOKORO_SERVER = os.path.join(_HERE, "kokoro", "kokoro_server.py")

# Edge (online Ryan voice, used as backup)
TTS_VOICE = "en-GB-RyanNeural"   # try "en-GB-ThomasNeural" for a different British voice
TTS_RATE = "+5%"                 # speaking speed, e.g. "-10%" slower, "+15%" faster
# Speech recognition. Vosk (small, always on) listens for "JARVIS" and notices when
# you stop talking; Whisper (accurate) then transcribes what you actually said.
USE_WHISPER = True
WHISPER_MODEL = "base.en"        # "base.en" ~0.5s per command; "small.en" ~1.5s, slightly better
WHISPER_THREADS = 8              # processor threads Whisper may use
WHISPER_SERVER = os.path.join(_HERE, "whisper", "whisper_server.py")
# Words you say a lot - names, apps, places. Whisper will favour these spellings.
# Words Whisper should expect (names it might otherwise mishear). The user's
# own apps, games and people are added from the speech_hints setting.
WHISPER_HINTS = "JARVIS, Spotify, Discord, Steam, YouTube, Chrome, VS Code."


def whisper_hints():
    extra = ", ".join(w for w in (profile.NAME, profile.CALL_ME, profile.SPEECH_HINTS) if w)
    return f"{WHISPER_HINTS} {extra}".strip()
LISTEN_TIMEOUT = 10             # seconds to wait for you to start talking
# How long to keep listening after you go quiet before JARVIS treats it as the
# end of what you're saying. The speech recogniser decides after ~0.5s of
# silence; this is EXTRA time on top, so a pause mid-thought doesn't cut you off.
# If you start talking again within it, it all counts as one request.
# Changeable by voice: "give me a bit longer to finish" (setting pause_seconds).
PAUSE_SECONDS = 0.8
# When the last word leaves the sentence hanging ("what's the weather like
# and...", "open the..."), wait this much longer again: you're probably not done.
UNFINISHED_EXTRA = 1.5
TRAILING_WORDS = set('''
and or but so because if when while then than that which who whose where to of
for with from into onto about like as at by in on the a an my your his her their
our its this these those some any um uh er erm hmm also plus is are was were be
can could would should will shall do does did have has had not if whether
'''.split())


def _pause_for(heard):
    """Seconds to wait for more after this much speech: longer when it trails off."""
    words = " ".join(heard).split()
    if words and words[-1] in TRAILING_WORDS:
        return PAUSE_SECONDS + UNFINISHED_EXTRA
    return PAUSE_SECONDS
SAMPLE_RATE = 16000

# Which microphone to use. Picked at startup by setup_mic() and remembered in
# mic.json. None = Windows default. Type 'mics' in JARVIS to pick a different one.
MIC_DEVICE = None
MIC_FILE = profile.data_file("mic.json")


def mic_name():
    import sounddevice as sd
    return sd.query_devices(MIC_DEVICE, kind="input")["name"]


def available_mics(rescan=True):
    """Microphones plugged in right now, as [(device_index, name)].
    rescan restarts the audio system so newly plugged-in mics show up: ONLY safe
    when nothing is recording (it crashes any open microphone stream)."""
    import sounddevice as sd
    if rescan:
        sd._terminate(); sd._initialize()
    mme = next(i for i, api in enumerate(sd.query_hostapis()) if api["name"] == "MME")
    return [(i, d["name"]) for i, d in enumerate(sd.query_devices())
            if d["hostapi"] == mme and d["max_input_channels"] > 0
            and "Sound Mapper" not in d["name"]]


def list_mics():
    return [name for _, name in available_mics()]


def _mic_level(index, seconds=0.6):
    """How loud a mic is right now (0 = silent). None if it won't open."""
    import numpy as np
    import sounddevice as sd
    try:
        rec = sd.rec(int(SAMPLE_RATE * seconds), samplerate=SAMPLE_RATE, channels=1,
                     dtype="int16", device=index)
        sd.wait()
        return int(np.abs(rec.astype(np.int32)).max())
    except Exception:
        return None


def _saved_mic():
    try:
        with open(MIC_FILE, encoding="utf-8") as f:
            return json.load(f).get("name")
    except (OSError, ValueError):
        return None


def _save_mic(name):
    with open(MIC_FILE, "w", encoding="utf-8") as f:
        json.dump({"name": name}, f, indent=2)


def setup_mic(read_line=input, force=False, ask=True):
    """Use the saved mic if it's plugged in; otherwise list the mics, test each
    one's sound level, and let you pick. The choice is saved to mic.json.
    ask=False (the app window): never ask here; use Windows' default mic instead,
    and the user can pick one in Settings."""
    global MIC_DEVICE
    mics = available_mics()
    if not mics:
        MIC_DEVICE = None
        print("Microphone: none detected. Plug one in, then type 'mics'.")
        return

    saved = _saved_mic()
    if not force:
        for index, name in mics:
            if name == saved:
                MIC_DEVICE = index
                return
        if saved:
            print(f"Your saved microphone '{saved}' isn't plugged in.")
        if not ask:
            MIC_DEVICE = None
            log.info("Using the Windows default microphone (saved one: %s)", saved)
            return

    print("\nMicrophones found (testing each one - say something!):")
    for number, (index, name) in enumerate(mics, 1):
        level = _mic_level(index)
        if level is None:
            status = "won't open"
        elif level > 1500:
            status = "HEARING YOU"
        elif level > 200:
            status = "quiet sound"
        else:
            status = "silent"
        print(f"  {number}. {name}   [{status}]")

    while True:
        choice = read_line(f"Pick a microphone (1-{len(mics)}): ").strip()
        if choice.isdigit() and 1 <= int(choice) <= len(mics):
            index, name = mics[int(choice) - 1]
            break
        print("Please type one of the numbers above.")

    MIC_DEVICE = index
    _save_mic(name)
    print(f"Microphone set to '{name}' and saved.\n")


# ==========================================
# SPEAKING
# ==========================================

def clean_for_speech(text):
    """Strip markdown symbols so JARVIS doesn't read out asterisks and hashes."""
    text = re.sub(r"```.*?```", " (code omitted) ", text, flags=re.S)
    text = re.sub(r"[*_#`>|]", "", text)
    text = re.sub(r"\[(.*?)\]\(.*?\)", r"\1", text)   # [link](url) -> link
    return re.sub(r"\s+", " ", text).strip()


# ==========================================
# BARGE-IN: interrupting JARVIS while he talks
# ==========================================
# While he's speaking, a small listener that only knows a few words runs on the
# microphone. Hearing one of them stops him mid-word (and main.py stops the brain
# too). To avoid stopping himself when his own voice comes out of the speakers,
# a word is ignored if it's in what he's saying right now.
# Afterwards main.py has him carry on from where he was (setting
# resume_after_interrupt), unless it was a "stop"-type word and nothing more was said.

BARGE_IN = True              # setting barge_in
MUTED = False                # the app window's mic button: stop listening
INTERRUPT_PHRASES = ["jarvis", "stop", "wait", "quiet", "enough", "cancel", "pause",
                     "hold on", "shut up", "be quiet", "that's enough"]
# The interrupt phrases that mean "stop" rather than "hold on a moment": if
# nothing more is said after one of these, he doesn't carry on
STOP_PHRASES = {"stop", "quiet", "enough", "cancel", "shut up", "be quiet", "that's enough"}
INTERRUPTED = threading.Event()   # set when the user cut in; cleared per request
INTERRUPT_PHRASE = ""             # the phrase the user cut in with
_speaking_now = []                # the last couple of sentences he's said (echo check)


class InterruptListener:
    """Listens for an interrupt phrase until stop() is called."""

    def __init__(self):
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="barge-in", daemon=True)

    def start(self):
        self._thread.start()
        return self

    def stop(self):
        self._stop.set()
        self._thread.join(timeout=1.5)

    @staticmethod
    def _not_his(text):
        """The words heard that aren't in what he's saying right now. His own voice
        comes back from the speakers mixed with the user's, so his words are
        SUBTRACTED and whatever is left is someone else talking."""
        said = set(re.findall(r"[a-z']+", " ".join(_speaking_now).lower()))
        return [w for w in re.findall(r"[a-z']+", text.lower()) if w not in said]

    @staticmethod
    def _phrase_in(text):
        for phrase in INTERRUPT_PHRASES:
            if re.search(r"\b" + re.escape(phrase) + r"\b", text):
                return phrase
        return None

    def _heard(self, text):
        """An interrupt phrase the USER said (not one of his own words), or None."""
        return self._phrase_in(" ".join(self._not_his(text)))

    def _run(self):
        global INTERRUPT_PHRASE
        from vosk import KaldiRecognizer
        try:
            # The FULL recogniser, not one limited to the interrupt words: a tiny
            # vocabulary forces every sound (including his own voice from the
            # speakers) into "stop" or "wait". The full one writes down what was
            # really said; his own words are subtracted (_not_his) and an interrupt
            # phrase in what's left means the user is talking.
            recognizer = KaldiRecognizer(_get_model(), SAMPLE_RATE)
            # ...plus the small one, which catches a short command the full one
            # mishears ("stop" as "starboard"). Its verdict only counts when the
            # full recogniser heard just a quick burst of one to three words that
            # aren't all his: a standalone command. His echo is a whole sentence,
            # and silence or noise is no words at all.
            spotter = KaldiRecognizer(_get_model(), SAMPLE_RATE,
                                      json.dumps(INTERRUPT_PHRASES + ["[unk]"]))
            spotted, spotted_at = None, 0.0
            burst_at = 0.0                # when a short burst of someone else was heard
            audio = queue.Queue()
            with _open_mic(audio):
                while not self._stop.is_set():
                    try:
                        chunk = audio.get(timeout=0.3)
                    except queue.Empty:
                        continue
                    if recognizer.AcceptWaveform(chunk):
                        text = json.loads(recognizer.Result()).get("text", "")
                        # A whole utterance (ended in silence) of 1-3 words that
                        # aren't all his: a standalone command. (In-progress guesses
                        # don't count: every sentence starts out as a word or two.)
                        if 1 <= len(text.split()) <= 3 and self._not_his(text):
                            burst_at = time.time()
                    else:
                        text = json.loads(recognizer.PartialResult()).get("partial", "")
                    if spotter.AcceptWaveform(chunk):
                        found = self._phrase_in(json.loads(spotter.Result()).get("text", ""))
                        if found:
                            spotted, spotted_at = found, time.time()
                    phrase = self._heard(text)
                    if not phrase and spotted and time.time() - spotted_at < 2 and \
                            time.time() - burst_at < 2 and \
                            not re.search(r"\b" + re.escape(spotted) + r"\b",
                                          " ".join(_speaking_now).lower()):
                        phrase = spotted
                    if phrase:
                        log.info("Interrupted by the user (heard %r)", phrase)
                        INTERRUPT_PHRASE = phrase
                        INTERRUPTED.set()
                        return
        except Exception as error:      # never let this break his speaking
            log.warning("Barge-in listener stopped: %s", error)


def _wait_while_playing(seconds, stop, tick=None):
    """Wait for audio to finish, or stop it early if the user interrupts.
    tick(seconds_played) is called about 30 times a second (the face's level)."""
    started = time.time()
    end = started + seconds
    while time.time() < end:
        if INTERRUPTED.is_set():
            stop()
            return
        if tick:
            tick(time.time() - started)
        time.sleep(0.03)


def _voice_levels(path, hop=0.03):
    """How loud a wav is over time, for the face: [(bass, mid), ...] every `hop`
    seconds, each 0..1 (low 60-300 Hz and middle 300-3000 Hz frequencies)."""
    import wave
    import numpy as np
    with wave.open(path) as w:
        rate, channels = w.getframerate(), w.getnchannels()
        data = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32)
    if channels > 1:
        data = data[::channels]
    data /= 32768.0
    step, size = int(rate * hop), 1024
    freqs = np.fft.rfftfreq(size, 1 / rate)
    low, middle = (freqs >= 60) & (freqs < 300), (freqs >= 300) & (freqs < 3000)
    window = np.hanning(size)
    levels = []
    for start in range(0, max(1, len(data) - size), step):
        spectrum = np.abs(np.fft.rfft(data[start:start + size] * window))
        db_low = 20 * np.log10(spectrum[low].mean() + 1e-9)
        db_mid = 20 * np.log10(spectrum[middle].mean() + 1e-9)
        # Typical speech -> about 0.35 bass / 0.25 mid, peaks about 0.5 (the range
        # the orb was designed for; higher flings the particles apart)
        levels.append((float(np.clip((db_low + 15) / 80, 0, 1)),
                       float(np.clip((db_mid + 22) / 60, 0, 1))))
    return levels, hop


def _play_mp3(path):
    """Play an mp3 with Windows' built-in media player API (no extra installs)."""
    winmm = ctypes.windll.winmm
    alias = f"jarvis{int(time.time() * 1000)}"
    winmm.mciSendStringW(f'open "{path}" type mpegvideo alias {alias}', None, 0, None)
    length = ctypes.create_unicode_buffer(32)
    winmm.mciSendStringW(f"status {alias} length", length, 32, None)   # milliseconds
    winmm.mciSendStringW(f"play {alias}", None, 0, None)
    try:
        seconds = int(length.value or 0) / 1000 + 0.05
    except ValueError:
        seconds = 10
    _wait_while_playing(seconds, lambda: winmm.mciSendStringW(f"stop {alias}", None, 0, None))
    winmm.mciSendStringW(f"close {alias}", None, 0, None)


def _play_audio(path):
    if INTERRUPTED.is_set():
        return
    media.hold()                  # pause any music while he talks
    try:
        _play_clip(path)
    finally:
        media.release()


def _play_clip(path):
    face.state("speaking")
    if path.endswith(".wav"):
        import wave
        with wave.open(path) as w:
            seconds = w.getnframes() / w.getframerate() + 0.05
        tick = None
        if face._listeners:                      # only work out levels if a face is watching
            try:
                levels, hop = _voice_levels(path)
                tick = lambda t: face.level(*levels[min(int(t / hop), len(levels) - 1)])
            except Exception as error:
                log.warning("Couldn't measure voice levels for the face: %s", error)
        winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC)
        _wait_while_playing(seconds, lambda: winsound.PlaySound(None, 0), tick)
        face.level(0, 0)
    else:
        _play_mp3(path)


class _Kokoro:
    """
    Keeps the Kokoro voice server (kokoro/kokoro_server.py, Python 3.12) running
    in the background so the voice only loads once. We send it one JSON line per
    sentence; it replies with the wav file path.
    """

    def __init__(self):
        self.proc = None
        self.lock = threading.Lock()
        self.counter = itertools.count()
        self.out_dir = os.path.join(tempfile.gettempdir(), "jarvis_kokoro")
        os.makedirs(self.out_dir, exist_ok=True)

    def _start(self):
        if not (os.path.exists(KOKORO_PYTHON) and os.path.exists(KOKORO_SERVER)):
            raise FileNotFoundError("Kokoro isn't installed in the kokoro folder")
        self.proc = subprocess.Popen(
            [KOKORO_PYTHON, "-I", KOKORO_SERVER, KOKORO_VOICE, str(KOKORO_SPEED),
             str(KOKORO_CLAUSE_PAUSE), str(KOKORO_SENTENCE_PAUSE), str(KOKORO_EFFECT),
             KOKORO_PROSODY, str(KOKORO_TEMPO_VARIETY), str(KOKORO_MOOD_STRENGTH),
             str(KOKORO_QUESTION_RISE), str(KOKORO_STATEMENT_FALL)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding="utf-8", bufsize=1, cwd=os.path.dirname(KOKORO_SERVER),
            creationflags=subprocess.CREATE_NO_WINDOW,
        )

    def synthesize(self, text, emotion="neutral"):
        with self.lock:
            if self.proc is None or self.proc.poll() is not None:
                self._start()
            path = os.path.join(self.out_dir, f"say_{next(self.counter) % 50}.wav")
            request = {"text": text, "output_file": path, "emotion": emotion}
            self.proc.stdin.write(json.dumps(request) + "\n")
            self.proc.stdin.flush()
            reply = self.proc.stdout.readline().strip()   # the file path when done
            if not reply:
                self.proc = None
                raise RuntimeError("Kokoro stopped unexpectedly")
            if reply.startswith("ERROR"):
                raise RuntimeError(reply)
        return path

    def stop(self):
        _kill_tree(self.proc)
        self.proc = None


def _kill_tree(proc):
    """Stop a background server AND the real Python it launched (venv starts two)."""
    if proc and proc.poll() is None:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       creationflags=subprocess.CREATE_NO_WINDOW)


_kokoro = _Kokoro()
_fish = fishspeech.FishServer()
ONLINE = tuple(online_voice.KEYRING_USERS)   # the paid online voices
_kokoro_broken = False   # once Kokoro fails, stay on the backup so the voice doesn't flip


def _use_kokoro():
    return TTS_ENGINE in ("kokoro", "fish", *ONLINE) and not _kokoro_broken


def warm_up():
    """Start the voice ahead of time so the first reply isn't slower. Fish Speech
    loads in the background (Kokoro speaks until it's ready)."""
    global _kokoro_broken
    if TTS_ENGINE == "fish":
        _fish.start_in_background()
    if _use_kokoro():
        try:
            _kokoro.synthesize("Ready.")
        except Exception as error:
            _kokoro_broken = True
            _warn(f"(Voice warning: Kokoro unavailable, using online voice: {error})")


def _synthesize(text, emotion="neutral"):
    """Turn text into an audio file with the chosen voice. Returns the file path."""
    global _kokoro_broken
    if TTS_ENGINE in ONLINE:
        try:
            return online_voice.synthesize(TTS_ENGINE, text)
        except Exception as error:
            log.info("Kokoro speaks this sentence: %s", error)
    if TTS_ENGINE == "fish" and _fish.ready.is_set():
        try:
            return _fish.synthesize(text)
        except Exception as error:
            log.info("Kokoro speaks this sentence: %s", error)
    if _use_kokoro():
        try:
            return _kokoro.synthesize(text, emotion)
        except Exception as error:
            _kokoro_broken = True
            _warn(f"\n(Voice warning: Kokoro failed, switching to online voice: {error})")
    return _synthesize_edge(text)


def _synthesize_edge(text):
    """Turn text into an mp3 file with Microsoft's neural voice."""
    import edge_tts

    # Cache each spoken phrase, so repeated lines like "Yes, sir?" play instantly
    key = hashlib.md5(f"{TTS_VOICE}|{TTS_RATE}|{text}".encode()).hexdigest()
    cache_dir = os.path.join(tempfile.gettempdir(), "jarvis_voice_cache")
    os.makedirs(cache_dir, exist_ok=True)
    path = os.path.join(cache_dir, key + ".mp3")
    if not os.path.exists(path):
        asyncio.run(edge_tts.Communicate(text, TTS_VOICE, rate=TTS_RATE).save(path))
    return path


def _speak_neural(text):
    _play_audio(_synthesize(text))


def _speak_offline(text):
    import pyttsx3

    engine = pyttsx3.init()
    engine.setProperty("rate", 185)
    engine.say(text)
    media.hold()
    try:
        engine.runAndWait()
    finally:
        media.release()


def synthesize_for_phone(text):
    """JARVIS's voice for the phone app: (audio bytes, file type such as ".wav").
    Made with the same voice as at the PC, but played on the phone."""
    text = clean_for_speech(strip_emotions(text))
    if not text:
        raise ValueError("Nothing to say.")
    path = _synthesize(text)
    with open(path, "rb") as f:
        return f.read(), os.path.splitext(path)[1].lower()


def speak(text):
    text = clean_for_speech(strip_emotions(text))
    if not text:
        return
    try:
        _speak_neural(text)
    except Exception as error:
        _warn(f"\n(Voice warning: using basic Windows voice for this line: {error})")
        _speak_offline(text)


# ==========================================
# EMOTIONS
# ==========================================
# JARVIS marks his mood with tags like [amused] in his reply. The tags are
# removed from what you see and hear; they only change HOW he says things
# (pace, pitch, volume, pauses - see EMOTIONS in kokoro/kokoro_server.py).

EMOTIONS = ("neutral", "warm", "happy", "amused", "excited", "proud", "curious",
            "surprised", "calm", "concerned", "serious", "sad", "apologetic",
            "nervous", "annoyed", "sarcastic")
_EMOTION_TAG = re.compile(r"\[\s*(" + "|".join(EMOTIONS) + r")\s*\]\s*", re.I)


def strip_emotions(text):
    return _EMOTION_TAG.sub("", text)


class EmotionFilter:
    """Removes emotion tags from streamed text for display (tags may arrive in pieces)."""

    def __init__(self):
        self.held = ""
        self.last_was_space = True   # True at the start, so leading spaces are dropped

    def _tidy(self, text):
        """Strip tags and avoid the double spaces a removed tag leaves behind."""
        text = re.sub(r" {2,}", " ", strip_emotions(text))
        if self.last_was_space:
            text = text.lstrip(" ")
        if text:
            self.last_was_space = text.endswith((" ", "\n"))
        return text

    def feed(self, piece):
        text = self.held + piece
        # Hold back a possible tag that hasn't finished arriving yet, e.g. "[amu"
        cut = text.rfind("[")
        if cut != -1 and "]" not in text[cut:] and len(text) - cut < 14:
            self.held, text = text[cut:], text[:cut]
        else:
            self.held = ""
        return self._tidy(text)

    def flush(self):
        text, self.held = self.held, ""
        return self._tidy(text)


class StreamingSpeaker:
    """
    Speaks a reply sentence-by-sentence WHILE the AI is still writing it.

    feed() takes text as it streams in. Each time a sentence is complete it is
    sent off to be voiced. One thread prepares the audio for upcoming sentences
    while another plays the current one, so there are no gaps.
    Call finish() at the end; it waits until JARVIS has stopped talking.
    """

    _SENTENCE_END = re.compile(r"(?<=[.!?])\s+|\n+")
    # For the very first chunk, also break at a comma so he starts talking sooner
    _FIRST_CLAUSE = re.compile(r"^(\S+(?:\s+\S+){2,}?,)\s+(.*)$", re.S)
    # After the first sentence, voice sentences in groups up to about this many
    # characters. Kokoro shapes the tone across the whole group, so he flows from
    # one sentence into the next instead of "resetting" every sentence.
    GROUP_CHARS = 160

    def __init__(self):
        from concurrent.futures import ThreadPoolExecutor

        self.buffer = ""
        self.pending = ""      # finished sentences waiting to be grouped
        self.pending_emotion = "neutral"
        self.emotion = "neutral"   # current mood; set by tags like [amused]
        self.started = False
        # Several sentences are voiced at the same time; they still play in order
        self.pool = ThreadPoolExecutor(max_workers=3)
        self.to_play = queue.Queue()
        self.listener = None      # the barge-in listener, while he's talking
        self.played = []          # sentences he started saying out loud (the last
                                  # one may have been cut off by an interruption)
        self.play_thread = threading.Thread(target=self._play_loop, daemon=True)
        self.play_thread.start()

    def feed(self, text):
        if INTERRUPTED.is_set():
            return                # the user cut in: say nothing more
        self.buffer += text
        # Splitting at a comma starts speech sooner, but each clip is voiced as its
        # own sentence, which makes the pitch jump. Only worth it for the slower
        # online voice; Kokoro is fast enough to wait for the full sentence.
        if not self.started and TTS_ENGINE == "edge":
            match = self._FIRST_CLAUSE.match(self.buffer)
            if match and not self._SENTENCE_END.search(match.group(1)):
                self._queue(match.group(1))
                self.buffer = match.group(2)
        parts = self._SENTENCE_END.split(self.buffer)
        # Everything except the last part is a finished sentence
        for sentence in parts[:-1]:
            self._add_sentence(sentence)
        self.buffer = parts[-1]

    def _split_by_emotion(self, sentence):
        """'[amused] Ha. [serious] However...' -> [('amused', 'Ha.'), ('serious', 'However...')]"""
        pieces = []
        last = 0
        for tag in _EMOTION_TAG.finditer(sentence):
            if sentence[last:tag.start()].strip():
                pieces.append((self.emotion, sentence[last:tag.start()]))
            self.emotion = tag.group(1).lower()
            last = tag.end()
        if sentence[last:].strip():
            pieces.append((self.emotion, sentence[last:]))
        return pieces

    def _add_sentence(self, sentence):
        for emotion, text in self._split_by_emotion(sentence):
            if not self.started:
                self._queue(text, emotion)        # first sentence alone: start talking ASAP
                continue
            # Only group sentences that share a mood
            if self.pending and emotion != self.pending_emotion:
                self._queue(self.pending, self.pending_emotion)
                self.pending = ""
            # Questions and exclamations get their own clip, so the rise at the
            # end lands on them (the voice shapes the END of each clip)
            if text.rstrip().endswith(("?", "!")):
                if self.pending:
                    self._queue(self.pending, self.pending_emotion)
                    self.pending = ""
                self._queue(text, emotion)
                continue
            self.pending = f"{self.pending} {text}".strip()
            self.pending_emotion = emotion
            if len(self.pending) >= self.GROUP_CHARS * 0.6:
                self._queue(self.pending, self.pending_emotion)
                self.pending = ""

    def finish(self):
        tail = self.buffer
        self.buffer = ""
        if tail.strip():
            self._add_sentence(tail)
        if self.pending:
            self._queue(self.pending, self.pending_emotion)
        self.pending = ""
        self.to_play.put(None)
        self.play_thread.join()
        self.pool.shutdown(wait=False)
        if self.listener:
            self.listener.stop()
            self.listener = None

    def _queue(self, sentence, emotion="neutral"):
        sentence = clean_for_speech(strip_emotions(sentence))
        if re.search(r"\w", sentence):
            self.started = True
            self.to_play.put((sentence, self.pool.submit(_synthesize, sentence, emotion)))

    def _play_loop(self):
        while (item := self.to_play.get()) is not None:
            sentence, future = item
            if INTERRUPTED.is_set():
                future.cancel()              # don't bother preparing it
                continue                     # drop the rest of what he was going to say
            if BARGE_IN and self.listener is None:
                self.listener = InterruptListener().start()
            _speaking_now[:] = (_speaking_now + [sentence])[-2:]
            self.played.append(sentence)
            try:
                _play_audio(future.result(timeout=15))
            except Exception as error:
                _warn(f"\n(Voice warning: using basic Windows voice for this line: {error})")
                try:
                    _speak_offline(sentence)
                except Exception:
                    pass


# ==========================================
# LISTENING
# ==========================================

_model = None


def _get_model():
    global _model
    if _model is None:
        from vosk import Model, SetLogLevel

        SetLogLevel(-1)  # hide Vosk's debug spam
        print("(Loading speech recognition...)")
        _model = Model(lang="en-us")
    return _model


def _open_mic(audio):
    import sounddevice as sd

    def callback(indata, frames, time_info, status):
        audio.put(bytes(indata))

    # 4000 samples = a quarter second per chunk, so JARVIS reacts quickly
    return sd.RawInputStream(samplerate=SAMPLE_RATE, blocksize=4000, dtype="int16",
                             channels=1, callback=callback, device=MIC_DEVICE)


# ------------------------------------------
# Whisper: accurate transcription of what you say (runs in the background)
# ------------------------------------------

class _Whisper:
    """Keeps the Whisper server (whisper/whisper_server.py, Python 3.12) running."""

    def __init__(self):
        self.proc = None
        self.lock = threading.Lock()
        self.broken = False
        self.wav = os.path.join(tempfile.gettempdir(), "jarvis_heard.wav")

    def _start(self):
        if not (os.path.exists(KOKORO_PYTHON) and os.path.exists(WHISPER_SERVER)):
            raise FileNotFoundError("Whisper isn't installed")
        self.proc = subprocess.Popen(
            [KOKORO_PYTHON, "-I", WHISPER_SERVER, WHISPER_MODEL, str(WHISPER_THREADS)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding="utf-8", bufsize=1, cwd=os.path.dirname(WHISPER_SERVER),
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        if not json.loads(self.proc.stdout.readline() or "{}").get("ready"):
            raise RuntimeError("Whisper failed to start")

    def transcribe(self, pcm):
        """pcm: raw 16 kHz 16-bit mono audio bytes. Returns the text."""
        import wave

        with self.lock:
            if self.proc is None or self.proc.poll() is not None:
                self._start()
            with wave.open(self.wav, "wb") as w:
                w.setnchannels(1); w.setsampwidth(2); w.setframerate(SAMPLE_RATE)
                w.writeframes(pcm)
            self.proc.stdin.write(json.dumps({"audio_file": self.wav, "hints": whisper_hints()}) + "\n")
            self.proc.stdin.flush()
            reply = json.loads(self.proc.stdout.readline() or '{"error": "Whisper stopped"}')
        if "error" in reply:
            raise RuntimeError(reply["error"])
        return reply["text"]

    def stop(self):
        _kill_tree(self.proc)
        self.proc = None


_whisper = _Whisper()


def shutdown():
    """Stop the background voice and Whisper servers."""
    for server in (_kokoro, _whisper, _fish):
        try:
            server.stop()
        except Exception:
            pass


import atexit  # noqa: E402
atexit.register(shutdown)   # always clean up the background servers when JARVIS exits


def warm_up_listening():
    """Load both recognizers up front so the first command isn't slow."""
    _get_model()
    if USE_WHISPER:
        try:
            with _whisper.lock:
                if _whisper.proc is None or _whisper.proc.poll() is not None:
                    _whisper._start()
        except Exception as error:
            _whisper.broken = True
            _warn(f"(Speech warning: Whisper unavailable, using basic recognition: {error})")


def _transcribe(pcm, fallback_text):
    """Accurate transcript of the recorded audio, or Vosk's guess if Whisper fails."""
    if not USE_WHISPER or _whisper.broken or len(pcm) < SAMPLE_RATE * 2 * 0.3:
        return fallback_text
    try:
        return _whisper.transcribe(pcm)
    except Exception as error:
        _whisper.broken = True
        _warn(f"\n(Speech warning: Whisper failed, using basic recognition: {error})")
        return fallback_text


def _clean_command(text):
    """Tidy a transcript into a command: drop surrounding punctuation."""
    return text.strip().strip(".,!?;: ").strip()


def transcribe_wav(data):
    """The words in a recording from the phone app (WAV bytes: 16 kHz, 16-bit, mono).
    Returns "" if it was too short or silent; raises ValueError if it isn't that kind
    of recording."""
    import io
    import wave
    try:
        with wave.open(io.BytesIO(data)) as w:
            right_kind = (w.getframerate(), w.getsampwidth(), w.getnchannels()) == (SAMPLE_RATE, 2, 1)
            pcm = w.readframes(w.getnframes())
    except (wave.Error, EOFError):
        raise ValueError("That isn't a WAV recording.")
    if not right_kind:
        raise ValueError("The recording must be 16 kHz, 16-bit, mono WAV.")
    if len(pcm) < SAMPLE_RATE * 2 * 0.3:
        return ""
    return _clean_command(_whisper.transcribe(pcm))


# ==========================================
# RECOGNISING THE USER'S VOICE (optional)
# ==========================================
# With ONLY_MY_VOICE on, JARVIS ignores speech that doesn't match the user's
# voiceprint (the TV, guests...). "Learn my voice" records a few sentences to make
# the voiceprint. Uses the Vosk speaker model (vosk-model-spk-0.4, 13 MB, from
# https://alphacephei.com/vosk/models) unpacked into the speaker folder.

SPEAKER_MODEL = os.path.join(_HERE, "speaker", "vosk-model-spk-0.4")
VOICEPRINT_FILE = profile.data_file("voiceprint.json")
ONLY_MY_VOICE = False      # setting only_my_voice
VOICE_MATCH = 0.55         # setting voice_match: 0..1, higher = stricter
MIN_VOICE_FRAMES = 80      # under ~0.8s of speech is too short to judge: accepted
ENROL_SENTENCES = [
    "Jarvis, what's the weather like today, and do I need a coat?",
    "Open Spotify and play something relaxing while I work.",
    "Remind me to call my mum at six o'clock this evening.",
    "How long will it take to drive to the shops right now?",
]
_speaker_model = None


def _voiceprint(pcm):
    """(voice vector, frames of speech) for some recorded audio."""
    global _speaker_model
    from vosk import KaldiRecognizer, SpkModel
    import numpy as np
    if _speaker_model is None:
        _speaker_model = SpkModel(SPEAKER_MODEL)
    recognizer = KaldiRecognizer(_get_model(), SAMPLE_RATE)
    recognizer.SetSpkModel(_speaker_model)
    recognizer.AcceptWaveform(pcm)
    result = json.loads(recognizer.FinalResult())
    if "spk" not in result:
        return None, 0
    return np.array(result["spk"]), result.get("spk_frames", 0)


def _saved_voiceprint():
    import numpy as np
    try:
        with open(VOICEPRINT_FILE, encoding="utf-8") as f:
            return np.array(json.load(f)["vector"])
    except (OSError, ValueError, KeyError):
        return None


def has_voiceprint():
    return _saved_voiceprint() is not None


def is_users_voice(pcm):
    """False only when ONLY_MY_VOICE is on and the voice clearly isn't the user's."""
    if not ONLY_MY_VOICE or not os.path.isdir(SPEAKER_MODEL):
        return True
    mine = _saved_voiceprint()
    if mine is None:
        return True
    try:
        vector, frames = _voiceprint(pcm)
    except Exception as error:
        log.warning("Voice check failed: %s", error)
        return True
    if vector is None or frames < MIN_VOICE_FRAMES:
        return True
    import numpy as np
    score = float(vector @ mine / np.linalg.norm(vector) / np.linalg.norm(mine))
    log.info("Voice match %.2f (needs %.2f)", score, VOICE_MATCH)
    return score >= VOICE_MATCH


def learn_voice(say=print):
    """Record the user reading a few sentences and save their voiceprint."""
    import numpy as np
    if not os.path.isdir(SPEAKER_MODEL):
        return "The speaker model isn't installed (see the speaker folder in voice.py)."
    def tell(text):
        """Show a line in the terminal and in the app window."""
        print(f"\n  {text}")
        face.note(text)

    vectors = []
    for number, sentence in enumerate(ENROL_SENTENCES, 1):
        tell(f'{number}/{len(ENROL_SENTENCES)}  Please read aloud:  "{sentence}"')
        _, pcm = listen(timeout=15, show=False, raw=True)
        vector, frames = _voiceprint(pcm) if pcm else (None, 0)
        if vector is None or frames < MIN_VOICE_FRAMES:
            tell("(Didn't catch enough of that - moving on.)")
            continue
        vectors.append(vector)
        tell("Got it.")
    if len(vectors) < 2:
        return "I didn't hear enough to learn your voice. Let's try again later."
    with open(VOICEPRINT_FILE, "w", encoding="utf-8") as f:
        json.dump({"vector": np.mean(vectors, axis=0).tolist(), "samples": len(vectors)}, f)
    log.info("Learned the user's voice from %d sentences", len(vectors))
    return f"I've learned your voice from {len(vectors)} sentences."


# Set when the user answers a question another way (the app's Yes/No buttons),
# so listen() stops waiting for a spoken answer. Cleared before each question.
STOP_LISTENING = threading.Event()


def listen(timeout=LISTEN_TIMEOUT, show=True, raw=False, give_up=None):
    """Record until you've finished talking (allowing pauses of up to
    PAUSE_SECONDS). Returns the text heard ('' if nothing, or if it wasn't the
    user's voice). raw=True returns (rough text, audio) without any checks.
    give_up: an optional check; if it turns true before you start talking, listening
    stops at once (e.g. a request has arrived from the phone and shouldn't wait)."""
    from vosk import KaldiRecognizer

    recognizer = KaldiRecognizer(_get_model(), SAMPLE_RATE)
    audio = queue.Queue()
    recorded, heard, done_at = [], [], None

    if MUTED and not raw:
        return ""                          # the mic is switched off in the app window
    if show:
        print("[Listening...]")
    started = time.time()
    with _open_mic(audio):
        while True:
            if STOP_LISTENING.is_set():        # answered another way (a button)
                return ("", b"") if raw else ""
            chunk = audio.get()
            if give_up and not heard and give_up():
                return ("", b"") if raw else ""
            recorded.append(chunk)
            if recognizer.AcceptWaveform(chunk):
                # The recogniser thinks a sentence ended. Wait a little longer in
                # case you're only pausing.
                rough = json.loads(recognizer.Result()).get("text", "")
                if rough:
                    heard.append(rough)
                    done_at = time.time() + _pause_for(heard)
                elif not heard:
                    recorded = recorded[-2:]   # keep a little lead-in, drop the silence
            elif json.loads(recognizer.PartialResult()).get("partial"):
                done_at = None                 # still talking
            elif not heard:
                if time.time() - started > timeout:
                    return ("", b"") if raw else ""
                recorded = recorded[-2:]
            if heard and done_at and time.time() >= done_at:
                pcm = b"".join(recorded)
                if raw:
                    return " ".join(heard), pcm
                if not is_users_voice(pcm):
                    print("(That didn't sound like you - ignoring it.)")
                    return ""
                # Whisper works out what you actually said, from the whole recording
                return _clean_command(_transcribe(pcm, " ".join(heard)))


# ==========================================
# WAKE WORD ("JARVIS")
# ==========================================

WAKE_WORDS = ("jarvis",)
# How Whisper may spell the name when it mishears it slightly
_WAKE_IN_TRANSCRIPT = re.compile(r"\b(jarvis|jarvas|jervis|javis|jarviss|jarves)\b[\s,.!?]*", re.I)


def _after_wake_word(text):
    """'hey jarvis what time is it' -> 'what time is it'. None if no wake word."""
    words = text.split()
    for i, word in enumerate(words):
        if word in WAKE_WORDS:
            return " ".join(words[i + 1:])
    return None


def _split_wake(transcript, said):
    """(command, direct). direct = the name was used to address JARVIS: at the
    start ("Jarvis, ...", "hey Jarvis ...") or the end ("..., Jarvis"). Otherwise
    he was only mentioned ("I told Jarvis to..."), and the whole sentence is
    returned so the brain can judge whether it was meant for him."""
    match = _WAKE_IN_TRANSCRIPT.search(transcript)
    if match:
        before = transcript[:match.start()].strip(" .,!?")
        after = transcript[match.end():].strip(" .,!?")
        if len(before.split()) <= 2:
            return _clean_command(after), True
        if not after:
            return _clean_command(before), True
        return _clean_command(transcript), False
    # Whisper didn't write the name: judge its position from the rough transcript
    words = said.split()
    i = words.index("jarvis") if "jarvis" in words else 0
    direct = i <= 2 or i == len(words) - 1
    rest = " ".join(words[i + 1:]) or " ".join(words[:i])
    return (_clean_command(transcript) if rest else ""), direct


def wait_for_wake_word(typed=None, events=None):
    """
    Listen constantly until someone says "JARVIS".

    Returns ("voice", command) when JARVIS was addressed ("Jarvis, what time is
    it?"); command may be "" if you just said "JARVIS". Returns ("mentioned",
    sentence) when he was only mentioned ("I told Jarvis to..."), ("typed",
    text) if something was typed into the `typed` queue meanwhile, or ("event",
    item) when a routine or reminder arrives in the `events` queue.
    """
    from vosk import KaldiRecognizer

    # Two listeners on the same audio:
    #  - name_spotter only knows the word "jarvis" (everything else is "[unk]"),
    #    which makes it much better at catching the name and ignoring look-alikes
    #  - recognizer follows normal speech, to tell when you've finished talking
    name_spotter = KaldiRecognizer(_get_model(), SAMPLE_RATE, json.dumps(["jarvis", "[unk]"]))
    recognizer = KaldiRecognizer(_get_model(), SAMPLE_RATE)
    audio = queue.Queue()
    recorded = []   # audio of the current sentence, for Whisper
    woke = False    # heard the name in the current sentence
    heard = []      # sentences since the name, while waiting out a pause
    done_at = None  # when the pause after the last sentence runs out

    def heard_name(result_json, key):
        return "jarvis" in json.loads(result_json).get(key, "").split()

    with _open_mic(audio):
        while True:
            if typed is not None and not typed.empty():
                return ("typed", typed.get())
            if events is not None and not events.empty() and not heard:
                return ("event", events.get())
            try:
                chunk = audio.get(timeout=0.5)
            except queue.Empty:
                continue
            if MUTED:
                continue                   # mic switched off: hear nothing
            recorded.append(chunk)

            # Only trust the name spotter's FINAL verdict - its in-progress guesses
            # briefly mistake things like "jar of..." for "jarvis"
            if name_spotter.AcceptWaveform(chunk):
                woke = woke or heard_name(name_spotter.Result(), "text")

            if recognizer.AcceptWaveform(chunk):          # a sentence ended
                text = json.loads(recognizer.Result()).get("text", "")
                if heard:
                    if text:                              # carried on after a pause
                        heard.append(text)
                        done_at = time.time() + _pause_for(heard)
                else:
                    woke = woke or heard_name(name_spotter.FinalResult(), "text")
                    if text and (woke or _after_wake_word(text) is not None):
                        # It's for JARVIS. Wait a little longer in case you're
                        # only pausing, then take everything you said.
                        heard = [text]
                        done_at = time.time() + _pause_for(heard)
                    else:
                        recorded, woke = recorded[-2:], False
                        name_spotter.Reset()
            elif json.loads(recognizer.PartialResult()).get("partial"):
                done_at = None if heard else done_at      # still talking
            elif not heard:
                recorded = recorded[-2:]   # silence: keep only a short lead-in

            if heard and done_at and time.time() >= done_at:
                said = " ".join(heard)
                pcm = b"".join(recorded)
                if not is_users_voice(pcm):
                    print("(Someone said my name, but it didn't sound like you - ignoring it.)")
                    recorded, heard, done_at, woke = [], [], None, False
                    name_spotter.Reset()
                    continue
                # Whisper transcribes the whole thing accurately
                transcript = _transcribe(pcm, said)
                command, direct = _split_wake(transcript, said)
                return ("voice" if direct else "mentioned", command)


def choose_mic(name):
    """Use (and save) the microphone with this name, e.g. picked in the app window."""
    global MIC_DEVICE
    for index, mic in available_mics():
        if mic == name:
            MIC_DEVICE = index
            _save_mic(name)
            return True
    return False
