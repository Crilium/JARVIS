"""The Fish Speech voice engine, against a stand-in server (no model needed):
setup checks, the voice sample, speaking, and falling back to Kokoro."""

import os
import sys
import time
import wave

import pytest

from jarvis import fishspeech, voice

FAKE_SERVER = r'''
"""Answers like Fish Speech's tools.api_server, instantly."""
import io, json, sys, wave
from http.server import BaseHTTPRequestHandler, HTTPServer
host, port = sys.argv[sys.argv.index("--listen") + 1].split(":")

def silence():
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(44100)
        w.writeframes(b"\0\0" * 4410)
    return buffer.getvalue()

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args): pass
    def do_GET(self):
        self.send_response(200); self.end_headers(); self.wfile.write(b"ok")
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert body["reference_id"] == "jarvis_voice" and body["use_memory_cache"] == "on"
        if "OOM" in body["text"]:
            self.send_response(500); self.end_headers()
            self.wfile.write(b"CUDA out of memory. Tried to allocate 20.00 MiB")
            return
        self.send_response(200); self.end_headers(); self.wfile.write(silence())

HTTPServer((host, int(port)), Handler).serve_forever()
'''


@pytest.fixture
def fish(tmp_path, monkeypatch):
    """A Fish Speech folder with the stand-in server, a model folder and a sample."""
    folder = tmp_path / "FishSpeech"
    (folder / "tools").mkdir(parents=True)
    (folder / "tools" / "__init__.py").write_text("")
    (folder / "tools" / "api_server.py").write_text(FAKE_SERVER)
    (folder / "checkpoints" / fishspeech.MODEL).mkdir(parents=True)
    sample = tmp_path / "butler.wav"
    with wave.open(str(sample), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(16000)
        w.writeframes(b"\0\0" * 1600)
    (tmp_path / "butler.txt").write_text("Good evening, sir.\n")
    monkeypatch.setattr(fishspeech, "FOLDER", str(folder))
    monkeypatch.setattr(fishspeech, "VOICE_SAMPLE", str(sample))
    monkeypatch.setattr(fishspeech, "_python", lambda: sys.executable)
    monkeypatch.setattr(fishspeech, "free_graphics_mb", lambda: 8000)
    server = fishspeech.FishServer()
    yield server
    server.stop()


def test_says_what_is_missing(fish, monkeypatch, tmp_path):
    assert fishspeech.why_unavailable() is None
    os.remove(tmp_path / "butler.txt")
    assert "words" in fishspeech.why_unavailable()
    monkeypatch.setattr(fishspeech, "VOICE_SAMPLE", "")
    assert "voice sample" in fishspeech.why_unavailable()
    monkeypatch.setattr(fishspeech, "FOLDER", "")
    assert "folder" in fishspeech.why_unavailable()


def test_the_voice_is_registered_once(fish):
    fishspeech.register_voice()
    folder = os.path.join(fishspeech.FOLDER, "references", fishspeech.REFERENCE_ID)
    assert open(os.path.join(folder, "sample.lab")).read() == "Good evening, sir."
    stamp = os.path.getmtime(os.path.join(folder, "sample.wav"))
    time.sleep(0.05)
    fishspeech.register_voice()                    # unchanged: not copied again
    assert os.path.getmtime(os.path.join(folder, "sample.wav")) == stamp


def test_not_started_without_graphics_memory(fish, monkeypatch):
    monkeypatch.setattr(fishspeech, "free_graphics_mb", lambda: 2000)
    with pytest.raises(fishspeech.FishError, match="graphics memory"):
        fish.start()


def test_speaks_a_sentence(fish):
    fish.start()
    path = fish.synthesize("Good morning, sir.")
    with wave.open(path) as w:
        assert w.getframerate() == 44100 and w.getnframes() == 4410


def test_out_of_memory_restarts_and_kokoro_covers(fish, monkeypatch):
    monkeypatch.setattr(voice, "_fish", fish)
    monkeypatch.setattr(voice, "TTS_ENGINE", "fish")
    monkeypatch.setattr(voice, "_kokoro_broken", False)
    spoken = []
    monkeypatch.setattr(voice._kokoro, "synthesize",
                        lambda text, emotion="neutral": spoken.append(text) or "kokoro.wav")
    fish.start()
    assert voice._synthesize("Hello, sir.").endswith(".wav") and not spoken   # Fish speaks
    assert voice._synthesize("OOM please") == "kokoro.wav"                    # Kokoro covers
    assert spoken == ["OOM please"] and fish.failures == 1
    assert fish.ready.wait(30), fish.broken                                    # restarted
    assert voice._synthesize("Back again.") != "kokoro.wav"


def test_gives_up_after_repeated_failures(fish, monkeypatch):
    monkeypatch.setattr(fishspeech, "MAX_RESTARTS", 1)
    fish.start()
    with pytest.raises(fishspeech.FishError):
        fish.synthesize("OOM")
    assert fish.broken and not fish.ready.is_set() and not fish.starting


def test_kokoro_speaks_while_fish_loads(monkeypatch):
    monkeypatch.setattr(voice, "TTS_ENGINE", "fish")
    monkeypatch.setattr(voice, "_kokoro_broken", False)
    monkeypatch.setattr(voice, "_fish", fishspeech.FishServer())      # not started
    monkeypatch.setattr(voice._kokoro, "synthesize", lambda text, emotion="neutral": "k.wav")
    assert voice._synthesize("Hello.") == "k.wav"


def test_switching_engine_setting(monkeypatch):
    import main
    started, stopped = [], []
    fake = fishspeech.FishServer()
    monkeypatch.setattr(fake, "start_in_background", lambda: started.append(1))
    monkeypatch.setattr(fake, "stop", lambda: stopped.append(1))
    monkeypatch.setattr(voice, "_fish", fake)
    monkeypatch.setattr(voice, "TTS_ENGINE", "kokoro")
    main._set_voice_engine("fish")
    assert voice.TTS_ENGINE == "fish" and started
    main._set_voice_engine("kokoro")
    assert stopped                                  # frees the graphics card


def test_importing_the_recording_and_words(tmp_path, monkeypatch):
    from jarvis import profile
    monkeypatch.setattr(profile, "DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(fishspeech, "VOICE_SAMPLE", "")
    assert "No voice sample" in fishspeech.sample_status()
    recording = tmp_path / "Recording (3).wav"
    with wave.open(str(recording), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(16000)
        w.writeframes(b"\0\0" * 16000 * 15)
    target, note = fishspeech.import_recording(str(recording))
    assert "15 s" in note and target.endswith(os.path.join("voice", "sample.wav"))
    monkeypatch.setattr(fishspeech, "VOICE_SAMPLE", target)
    assert "Now add the words" in fishspeech.sample_status()
    words = tmp_path / "words.txt"
    words.write_bytes("Good evening.\r\nI've finished — sir.".encode("utf-16"))   # Notepad UTF-16
    assert "Good evening. I've finished — sir." in fishspeech.import_words(str(words))
    assert "ready" in fishspeech.sample_status()


def test_rejects_files_that_wont_work(tmp_path):
    bad = tmp_path / "song.wav"
    bad.write_bytes(b"ID3 not a wave file")
    with pytest.raises(ValueError, match="WAV"):
        fishspeech.import_recording(str(bad))
    empty = tmp_path / "empty.txt"
    empty.write_text("  \n")
    with pytest.raises(ValueError, match="empty"):
        fishspeech.import_words(str(empty))


def test_new_words_register_the_voice_again(fish, tmp_path):
    fishspeech.register_voice()
    (tmp_path / "butler.txt").write_text("Good morning, sir.")
    fishspeech.register_voice()
    lab = os.path.join(fishspeech.FOLDER, "references", fishspeech.REFERENCE_ID, "sample.lab")
    assert open(lab).read() == "Good morning, sir."


def test_new_voice_restarts_fish_even_while_loading(fish, monkeypatch):
    from jarvis import face
    notes = []
    monkeypatch.setattr(face, "note", notes.append)
    fish.start_in_background()
    fish.restart()                               # while it's still loading
    assert fish.ready.wait(30), fish.broken
    deadline = time.time() + 30
    while fish.starting and time.time() < deadline:
        time.sleep(0.05)
    assert not fish.again and fish.broken is None
    assert notes[-1] == "Fish voice ready"
    first = fish.proc
    fish.restart()                               # once it's running
    assert fish.ready.wait(30) and fish.proc is not first


def test_setting_a_new_sample_reloads_fish(monkeypatch):
    import main
    restarted = []
    monkeypatch.setattr(fishspeech, "VOICE_SAMPLE", "")      # put back afterwards
    monkeypatch.setattr(voice._fish, "restart", lambda: restarted.append(1))
    monkeypatch.setattr(fishspeech, "why_unavailable", lambda: None)
    monkeypatch.setattr(voice, "TTS_ENGINE", "kokoro")
    main._set_voice_sample("a.wav")
    assert not restarted                         # not using Fish: nothing to reload
    monkeypatch.setattr(voice, "TTS_ENGINE", "fish")
    main._set_voice_sample("b.wav")
    assert restarted and fishspeech.VOICE_SAMPLE == "b.wav"
