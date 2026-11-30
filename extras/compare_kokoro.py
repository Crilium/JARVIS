"""
Hear Kokoro's British voices (and some blends) say the same line, so you can pick one.

    python compare_kokoro.py           -> the 4 British men
    python compare_kokoro.py blends    -> Daniel blended with the other men
    python compare_kokoro.py jarvis    -> the current voice with the AI sheen at 0, 0.5, 1
    python compare_kokoro.py prosody   -> the current voice with different intonation styles
    python compare_kokoro.py all       -> British men and women
    python compare_kokoro.py inflection -> versions A-E of the same reply, to find what sounds off

Then set KOKORO_VOICE in voice.py to your favourite, e.g.
    KOKORO_VOICE = "bm_daniel"
    KOKORO_VOICE = "bm_daniel:0.7+bm_george:0.3"
"""
import sys

import os  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from jarvis import voice  # noqa: E402

mode = sys.argv[1] if len(sys.argv) > 1 else "men"
voices = ["bm_daniel", "bm_george", "bm_lewis", "bm_fable"]
effects = [voice.KOKORO_EFFECT]
prosodies = [voice.KOKORO_PROSODY]
if mode == "prosody":
    voices = [voice.KOKORO_VOICE]
    prosodies = ["", "bm_fable:0.5+bm_george:0.5", "bm_fable", "bm_fable:0.5+am_fenrir:0.5"]
elif mode == "jarvis":
    voices = [voice.KOKORO_VOICE]
    effects = [0, 0.5, 1.0]
if mode == "blends":
    voices = ["bm_daniel",
              "bm_daniel:0.7+bm_george:0.3",
              "bm_daniel:0.7+bm_lewis:0.3",
              "bm_daniel:0.7+bm_fable:0.3",
              "bm_daniel:0.5+bm_george:0.5"]
elif mode == "all":
    voices += ["bf_emma", "bf_alice", "bf_isabella", "bf_lily"]

LINE = ("Ah, good evening, sir. I took the liberty of running a full diagnostic "
        "while you were away - everything checks out, though I must say, the coffee "
        "machine is looking rather tired.")

if mode == "inflection":
    REPLY = "Good evening, sir. The suit is ready. Shall I bring it round to the workshop for you?"
    VERSIONS = [
        ("A", "plain voice: no question shaping, no AI effect", 0.0, 0.0, 0.0),
        ("B", "CURRENT: question shaping + AI effect", voice.KOKORO_QUESTION_RISE, voice.KOKORO_STATEMENT_FALL, voice.KOKORO_EFFECT),
        ("C", "question shaping, NO AI effect", voice.KOKORO_QUESTION_RISE, voice.KOKORO_STATEMENT_FALL, 0.0),
        ("D", "GENTLER question shaping + AI effect", voice.KOKORO_QUESTION_RISE / 2, voice.KOKORO_STATEMENT_FALL / 2, voice.KOKORO_EFFECT),
        ("E", "no question shaping, WITH AI effect", 0.0, 0.0, voice.KOKORO_EFFECT),
    ]
    print("Loading Kokoro...")
    for letter, label, rise, fall, fx in VERSIONS:
        voice.KOKORO_QUESTION_RISE, voice.KOKORO_STATEMENT_FALL, voice.KOKORO_EFFECT = rise, fall, fx
        voice._kokoro.stop()
        voice._kokoro.proc = None
        print(f"\n>> {letter}: {label}")
        for sentence in ["Good evening, sir.", "The suit is ready.",
                         "Shall I bring it round to the workshop for you?"]:
            voice._play_audio(voice._kokoro.synthesize(sentence))
    voice._kokoro.stop()
    print("\nWhich letter sounded best? Tell Claude, and what sounded off in the others.")
    sys.exit()

print("Loading Kokoro...")
for name in voices:
    for fx in effects:
        for prosody in prosodies:
            voice.KOKORO_VOICE, voice.KOKORO_EFFECT, voice.KOKORO_PROSODY = name, fx, prosody
            voice._kokoro.stop()          # restart the engine with the new voice
            voice._kokoro.proc = None
            print(f"\n>> {name}   (effect {fx}, intonation from: {prosody or 'own voice'})")
            voice._play_audio(voice._kokoro.synthesize(LINE))

voice._kokoro.stop()
print('\nDone. Set KOKORO_VOICE, KOKORO_EFFECT and KOKORO_PROSODY in voice.py.')
