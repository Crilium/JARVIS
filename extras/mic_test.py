"""
Microphone check for JARVIS: shows a live level meter and the words it hears.

    python mic_test.py

Talk normally (say "JARVIS, what time is it?"). Press Ctrl+C to stop.
"""
import json
import queue
import sys

import numpy as np

import os  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from jarvis import voice  # noqa: E402

voice.setup_mic()
print(f"Testing: {voice.mic_name()}")
print("Speak now - say 'JARVIS, what time is it?'  (Ctrl+C to stop)\n")

from vosk import KaldiRecognizer  # noqa: E402

recognizer = KaldiRecognizer(voice._get_model(), voice.SAMPLE_RATE)
audio = queue.Queue()
loudest = 0
try:
    with voice._open_mic(audio):
        while True:
            chunk = audio.get()
            level = int(np.abs(np.frombuffer(chunk, np.int16)).max())
            loudest = max(loudest, level)
            bar = "#" * min(40, level // 400)
            sys.stdout.write(f"\r  level {level:5d} |{bar:<40}| ")
            sys.stdout.flush()
            if recognizer.AcceptWaveform(chunk):
                text = json.loads(recognizer.Result()).get("text", "")
                if text:
                    wake = "  <-- wake word heard!" if "jarvis" in text.split() else ""
                    print(f"\n  heard: \"{text}\"{wake}")
except KeyboardInterrupt:
    pass

print(f"\n\nLoudest level: {loudest}")
if loudest < 500:
    print("That's almost silent. Check the mic isn't muted (mute button / Windows Sound settings),")
    print("is plugged in, and that MIC_DEVICE in voice.py is the mic you're talking into.")
    print("Microphones found:", ", ".join(voice.list_mics()))
else:
    print("The mic is picking you up fine.")
