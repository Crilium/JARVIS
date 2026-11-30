"""
Whisper speech recognition server for JARVIS. Runs under the Python 3.12
environment in kokoro\env (Whisper doesn't support Python 3.15 yet).
voice.py starts it automatically - you never need to run this yourself.

Usage: whisper_server.py <model> <cpu_threads>
  <model> e.g. "base.en" (fast, accurate), "small.en" (slower, a bit more accurate)

Protocol (one line each way):
  JARVIS sends:   {"audio_file": "C:/.../heard.wav", "hints": "JARVIS, Spotify, ..."}
  server replies: {"text": "what you said"}  or  {"error": "<reason>"}
"""
import json
import os
import sys
import wave

import numpy as np
from faster_whisper import WhisperModel

HERE = os.path.dirname(os.path.abspath(__file__))
model_name = sys.argv[1] if len(sys.argv) > 1 else "base.en"
threads = int(sys.argv[2]) if len(sys.argv) > 2 else 8

model = WhisperModel(model_name, device="cpu", compute_type="int8", cpu_threads=threads,
                     download_root=os.path.join(HERE, "models"))
model.transcribe(np.zeros(16000, np.float32), language="en")   # warm up


def load(path):
    with wave.open(path) as w:
        audio = np.frombuffer(w.readframes(w.getnframes()), np.int16)
    return audio.astype(np.float32) / 32768


print(json.dumps({"ready": True}), flush=True)
for line in sys.stdin:
    try:
        request = json.loads(line)
        segments, _ = model.transcribe(
            load(request["audio_file"]),
            language="en",
            beam_size=5,
            without_timestamps=True,
            # Words you use a lot (names, apps). Whisper leans toward these spellings.
            initial_prompt=request.get("hints") or None,
            # Don't invent words during silence
            no_speech_threshold=0.6,
            condition_on_previous_text=False,
        )
        text = " ".join(s.text.strip() for s in segments if s.no_speech_prob < 0.6).strip()
        print(json.dumps({"text": text}), flush=True)
    except Exception as error:
        print(json.dumps({"error": str(error)}), flush=True)
