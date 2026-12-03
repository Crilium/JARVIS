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
    return tidy(audio.astype(np.float32) / 32768)


def tidy(audio):
    """Clean up the recording before Whisper hears it. Removes the constant
    offset some microphones add, and turns up quiet recordings (a mic far away
    or set low) so speech reaches a normal level. Loud recordings are left alone,
    and the boost is capped so background hiss isn't blown up into "speech"."""
    if not audio.size:
        return audio
    audio = audio - audio.mean()
    peak = float(np.abs(audio).max())
    if 0 < peak < 0.5:
        audio = audio * min(0.5 / peak, 8.0)
    return audio


# Whisper's built-in voice detector (Silero) cuts out the stretches with no
# speech before transcribing. Less audio to read means it's a little faster, and
# it stops Whisper "hearing" words in fan noise or silence ("Thank you.").
# Settings are gentle so soft or slow speech isn't cut off.
VAD = dict(threshold=0.4, min_silence_duration_ms=600, speech_pad_ms=300)


def transcribe(audio, hints, vad):
    segments, _ = model.transcribe(
        audio,
        language="en",
        beam_size=5,
        without_timestamps=True,
        # Words you use a lot (names, apps). Whisper leans toward these spellings.
        initial_prompt=hints or None,
        # Whisper skips a piece as silence only when it both thinks there's no
        # speech AND isn't confident about the words, so clear speech is kept
        no_speech_threshold=0.6,
        log_prob_threshold=-1.0,
        condition_on_previous_text=False,
        vad_filter=vad,
        vad_parameters=VAD if vad else None,
    )
    return " ".join(s.text.strip() for s in segments).strip()


print(json.dumps({"ready": True}), flush=True)
for line in sys.stdin:
    try:
        request = json.loads(line)
        audio, hints = load(request["audio_file"]), request.get("hints")
        text = transcribe(audio, hints, vad=True)
        if not text:
            # JARVIS only sends audio after hearing words, so if the voice
            # detector found none it was probably too strict: try once without it
            text = transcribe(audio, hints, vad=False)
        print(json.dumps({"text": text}), flush=True)
    except Exception as error:
        print(json.dumps({"error": str(error)}), flush=True)
