"""
Kokoro voice server for JARVIS. Runs under the Python 3.12 environment in
kokoro\env (Kokoro doesn't support Python 3.15 yet). voice.py starts it
automatically - you never need to run this yourself.

Usage: kokoro_server.py <voice> <speed> <clause_pause> <sentence_pause> <effect> [<prosody>]
  <voice>   is one voice ("bm_daniel") or a blend ("bm_daniel:0.7+bm_george:0.3")
  <effect>  0 = clean voice, 1 = full "AI assistant" sheen (doubling + room + presence)
  <prosody> optional voice/blend whose intonation (rise and fall, rhythm) replaces
            the main voice's, while keeping the main voice's sound. "" = off.
  <tempo_variety> how much his pace drifts between sentences, e.g. 0.07 = about 7%
  <mood_strength> how strongly moods change his delivery: 1 = as in the table, 1.6 = stronger
  <question_rise> semitones his pitch rises at the end of a yes/no question (0 = off)
  <statement_fall> semitones his pitch falls at the end of a statement (0 = off)

Protocol (one line each way):
  JARVIS sends:   {"text": "...", "output_file": "C:/.../say_1.wav", "emotion": "amused"}
  server replies: the output file path when done, or "ERROR: <reason>"
"""
import json
import os
import re
import sys

import numpy as np
import soundfile as sf
from kokoro_onnx import Kokoro

HERE = os.path.dirname(os.path.abspath(__file__))
args = sys.argv[1:] + [None] * 10
voice_spec = args[0] or "bm_daniel"
speed = float(args[1] or 1.0)
clause_pause = float(args[2] or 0.1)
sentence_pause = float(args[3] or 0.25)
effect = float(args[4] or 0.0)
prosody_spec = args[5] or ""
tempo_variety = float(args[6] or 0.0)
mood_strength = float(args[7] or 1.0)
question_rise = float(args[8] or 0.0)
statement_fall = float(args[9] or 0.0)

kokoro = Kokoro(os.path.join(HERE, "kokoro-v1.0.onnx"), os.path.join(HERE, "voices-v1.0.bin"))


def load_voice(spec):
    """'bm_daniel' -> that voice. 'bm_daniel:0.7+bm_george:0.3' -> a weighted mix."""
    parts = []
    for item in spec.split("+"):
        name, _, weight = item.partition(":")
        parts.append((name.strip(), float(weight or 1)))
    total = sum(w for _, w in parts)
    return sum(kokoro.get_voice_style(name) * (w / total) for name, w in parts).astype(np.float32)


# A Kokoro voice is 256 numbers: the first 128 shape the SOUND of the voice,
# the last 128 shape its INTONATION and rhythm. JARVIS keeps one sound, while
# his intonation comes from <prosody> and is made calmer or livelier per mood.
voice = load_voice(voice_spec)


# How each emotion changes the delivery. His voice and pitch stay the same;
# moods change his INFLECTION (how much his voice rises and falls within a
# sentence) plus a little pace and pausing.
#   inflection - -1 = flat and steady, 0 = normal, +1 = lively and lilting, 1.5 = very animated
#   pace       - speaking speed multiplier
#   pause      - multiplier on the pauses at commas and between sentences
#   volume     - loudness multiplier (kept small so he still sounds like himself)
EMOTIONS = {
    "neutral":    dict(inflection=0.0,  pace=1.00, pause=1.0,  volume=1.00),
    "warm":       dict(inflection=0.4,  pace=0.96, pause=1.15, volume=0.96),
    "happy":      dict(inflection=1.2,  pace=1.06, pause=0.85, volume=1.04),
    "amused":     dict(inflection=1.0,  pace=1.04, pause=0.9,  volume=1.00),
    "excited":    dict(inflection=1.5,  pace=1.12, pause=0.7,  volume=1.08),
    "proud":      dict(inflection=0.6,  pace=0.98, pause=1.1,  volume=1.04),
    "curious":    dict(inflection=0.9,  pace=1.02, pause=1.0,  volume=1.00),
    "surprised":  dict(inflection=1.5,  pace=1.08, pause=0.8,  volume=1.06),
    "calm":       dict(inflection=-0.8, pace=0.92, pause=1.35, volume=0.93),
    "concerned":  dict(inflection=-0.5, pace=0.94, pause=1.25, volume=0.95),
    "serious":    dict(inflection=-1.0, pace=0.94, pause=1.3,  volume=1.00),
    "sad":        dict(inflection=-1.0, pace=0.84, pause=1.7,  volume=0.85),
    "apologetic": dict(inflection=-0.6, pace=0.91, pause=1.3,  volume=0.90),
    "nervous":    dict(inflection=0.5,  pace=1.12, pause=0.65, volume=0.94),
    "annoyed":    dict(inflection=-0.4, pace=1.05, pause=0.8,  volume=1.07),
    "sarcastic":  dict(inflection=0.7,  pace=0.94, pause=1.35, volume=1.00),
}
# The intonation used at the lively end: 40% from a very expressive voice.
# (Measured to add inflection while keeping his pitch the same.)
LIVELY_DONOR = "am_fenrir:0.4"
# Inflection limits. Higher values push his highest notes up toward ~200 Hz,
# where this voice starts to sound strained.
INFLECTION_MIN, INFLECTION_MAX = -1.6, 1.2
# Extra liveliness for questions/exclamations. Off: it made questions start
# higher without making them sound more like questions.
QUESTION_LIVELINESS = {"yesno": 0.0, "wh": 0.0, "exclaim": 0.0}


def strengthen(e):
    """Scale a mood's distance from neutral by mood_strength, within safe limits."""
    def scale(value, neutral, lo, hi):
        return float(np.clip(neutral + (value - neutral) * mood_strength, lo, hi))
    return dict(inflection=scale(e["inflection"], 0.0, INFLECTION_MIN, INFLECTION_MAX),
                pace=scale(e["pace"], 1.0, 0.7, 1.3),
                pause=scale(e["pause"], 1.0, 0.5, 2.5),
                volume=scale(e.get("volume", 1.0), 1.0, 0.7, 1.15))


EMOTIONS = {name: strengthen(e) for name, e in EMOTIONS.items()}


_intonation = {}


def style_for(level):
    """The voice with a given amount of inflection (-1.6 flat ... +3 very lively)."""
    level = float(np.clip(level, INFLECTION_MIN, INFLECTION_MAX))
    calm, normal, lively = _intonation["calm"], _intonation["normal"], _intonation["lively"]
    target = normal + level * ((lively - normal) if level > 0 else (normal - calm))
    style = voice.copy()
    style[..., 128:] = target
    return style.astype(np.float32)


def build_mood_voices():
    """Pre-build one voice per mood: same sound, different amounts of inflection."""
    calm = voice[..., 128:].copy()                         # the voice's own, steadier intonation
    normal = (load_voice(prosody_spec)[..., 128:] if prosody_spec else calm)
    donor_name, _, donor_w = LIVELY_DONOR.partition(":")
    w = float(donor_w or 0.4)
    lively = (1 - w) * normal + w * kokoro.get_voice_style(donor_name)[..., 128:]
    _intonation.update(calm=calm, normal=normal, lively=lively)
    return {name: style_for(e["inflection"]) for name, e in EMOTIONS.items()}


_drift = 0.0   # slowly wandering tempo, so consecutive sentences don't jump around
_rng = np.random.default_rng()


def tempo_for(text):
    """
    A natural pace for this sentence: people rattle off short asides quickly,
    slow slightly for questions and long explanations, and drift a little in
    between. Returns a speed multiplier around 1.0.
    """
    global _drift
    if tempo_variety <= 0:
        return 1.0
    _drift = 0.55 * _drift + 0.45 * _rng.uniform(-1, 1)   # smoothed random walk
    words = len(text.split())
    shape = 0.0
    if words <= 6:
        shape += 0.6          # short lines: brisk
    elif words >= 22:
        shape -= 0.3          # long explanations: a touch more deliberate
    if text.rstrip().endswith("?"):
        shape -= 0.4          # questions: slightly slower, more inviting
    if text.rstrip().endswith("!"):
        shape += 0.4
    return float(np.clip(1 + tempo_variety * (_drift + shape), 0.85, 1.2))


def say(text, emotion="neutral"):
    if emotion not in EMOTIONS:
        emotion = "neutral"
    e = EMOTIONS[emotion]
    # Questions get livelier intonation from the voice model itself, so the
    # whole sentence sounds inquisitive. This is Kokoro choosing the melody, so
    # it stays natural (unlike forcing the pitch afterwards, which strains it).
    boost = QUESTION_LIVELINESS.get(sentence_kind(text), 0.0)
    style = mood_voices[emotion] if boost == 0 else style_for(e["inflection"] + boost)
    samples, rate = kokoro.create(text, voice=style,
                                  speed=speed * e["pace"] * tempo_for(text),
                                  lang="en-gb",
                                  clause_pause=clause_pause * e["pause"],
                                  sentence_pause=sentence_pause * e["pause"])
    return samples.astype(np.float64) * e.get("volume", 1.0), rate


WH_WORDS = ("what", "why", "how", "where", "when", "who", "whom", "whose", "which")


def sentence_kind(text):
    """'yesno' question, 'wh' question, 'exclaim', or 'statement' (judged on the last sentence)."""
    last = text.strip().rstrip("\"')")
    if last.endswith("?"):
        # Find the start of the final question, e.g. "Very well. What next?" -> "What next?"
        question = re.split(r"(?<=[.!])\s+", last)[-1].lower().lstrip("\"'([ ")
        first_word = re.split(r"\W+", question, maxsplit=1)[0]
        return "wh" if first_word in WH_WORDS else "yesno"
    if last.endswith("!"):
        return "exclaim"
    return "statement"


def ending_shape(text):
    """
    How the END of this sentence should sound: (target semitones vs his normal
    pitch, mode). mode "rise" = steer up to the target; "lift" = only ever raise;
    "settle" = only ever lower.
    Yes/no questions rise; wh- questions and exclamations lift gently (in
    British English wh- questions mostly fall or stay level); statements settle.
    """
    kind = sentence_kind(text)
    if kind == "yesno":
        return question_rise, "rise"
    if kind in ("wh", "exclaim"):
        return question_rise * 0.35, "lift"
    return -statement_fall, "settle"


def body_plan(kind, u, drift, deviation):
    """
    How far (semitones) to move the pitch at position u (0 = start, 1 = where the
    ending begins) for the main part of the sentence.
      drift     - his natural pitch drift here vs the sentence average
                  (statements start above average and drift below it)
      deviation - how far this moment is above/below that drift (word stress)
    """
    q = question_rise / 3   # scales everything with the question setting
    if kind == "yesno":
        # Cancel the downward drift, sit a touch higher and climb gently, with a
        # little more lift on stressed words: the whole sentence sounds like asking
        return q * (-drift + 0.8 + 1.0 * u) + 0.15 * q * deviation
    if kind == "wh":
        # Start high on the question word, then come down naturally
        return q * 1.3 * (1 - u) ** 1.5 + 0.1 * q * deviation
    if kind == "exclaim":
        return q * 0.5 + 0.2 * q * deviation   # brighter, more emphatic
    return 0.0 * u


def track_pitch(x, rate, hop, low=1.6):
    """Pitch (Hz) every `hop` samples; 0 where there's no clear voiced sound.
    Values below median/low are treated as tracking mistakes and dropped."""
    frame = int(rate * 0.03)
    lo, hi = int(rate / 320), int(rate / 60)
    f0 = np.zeros(len(x) // hop + 1)
    for k, i in enumerate(range(0, len(x), hop)):
        seg = x[max(0, i - frame // 2): i + frame // 2]
        if len(seg) < frame or np.sqrt(np.mean(seg ** 2)) < 0.015:
            continue
        seg = seg - seg.mean()
        ac = np.correlate(seg, seg, "full")[len(seg) - 1:]
        lag = lo + int(np.argmax(ac[lo:hi]))
        if ac[lag] > 0.4 * ac[0]:
            f0[k] = rate / lag
    voiced = f0 > 0
    if voiced.sum() > 3:   # drop octave mistakes
        med = np.median(f0[voiced])
        f0[voiced & ((f0 < med / low) | (f0 > med * 1.6))] = 0
    return f0


def psola(x, rate, hop, ratio):
    """
    Change the pitch by `ratio` (one value per hop) without changing length or
    voice quality, using Praat - the standard tool speech scientists use for
    this. It re-spaces the individual voice pulses (closer = higher), which is
    far smoother than simpler methods; it even evens out Kokoro's own roughness.
    """
    import parselmouth
    from parselmouth.praat import call

    snd = parselmouth.Sound(x, sampling_frequency=rate)
    manip = call(snd, "To Manipulation", 0.01, 60, 320)
    tier = call(manip, "Extract pitch tier")
    n = call(tier, "Get number of points")
    points = [(call(tier, "Get time from index", i), call(tier, "Get value at index", i))
              for i in range(1, n + 1)]
    call(tier, "Remove points between", 0, snd.duration)
    for t, hz in points:
        k = min(int(t * rate / hop), len(ratio) - 1)
        call(tier, "Add point", t, hz * float(ratio[k]))
    call([tier, manip], "Replace pitch tier")
    y = call(manip, "Get resynthesis (overlap-add)").values[0]
    # Keep exactly the original length
    return np.pad(y, (0, max(0, len(x) - len(y))))[:len(x)]


def shape_intonation(x, rate, text, span=0.5):
    """
    Reshape the melody of the WHOLE sentence to fit what kind of sentence it is,
    following his actual pitch so it stays natural:
      - yes/no questions: no downward drift, gently climbing, more lift on key
        words, then a rise at the end
      - wh- questions: start high on the question word, come down, lift at the end
      - exclamations: brighter and more emphatic
      - statements: left as they are, settling at the end
    """
    if question_rise <= 0 and statement_fall <= 0:
        return x            # pitch reshaping switched off: keep Kokoro's natural melody
    kind = sentence_kind(text)
    semitones, mode = ending_shape(text)
    if len(x) < rate * 0.4 or (kind == "statement" and abs(semitones) < 0.05):
        return x
    loud = np.flatnonzero(np.abs(x) > 0.02)
    if len(loud) == 0:
        return x
    end = loud[-1] + 1
    start = max(0, end - int(rate * min(span, 0.4 * end / rate)))

    hop = int(rate * 0.005)
    # Also keep low, creaky pitch (down to half his normal) - that's how the
    # voice trails off at the end, and it's exactly what we need to reshape
    f0 = track_pitch(x, rate, hop, low=2.2)
    voiced_all = f0[f0 > 0]
    if len(voiced_all) < 10:
        return x
    normal = np.median(voiced_all)
    target_end = normal * 2 ** (semitones / 12)
    k0, k1 = start // hop, min(end // hop, len(f0) - 1)
    ratio = np.ones(len(f0))

    # --- The body of the sentence (everything before the ending) ---
    body_end_shift = 0.0
    body = [k for k in range(0, k0) if f0[k] > 0]
    if kind != "statement" and len(body) >= 8:
        kb = body[0]
        u = np.array([(k - kb) / max(1, k0 - kb) for k in body])
        s = 12 * np.log2(f0[body] / normal)
        slope, offset = np.polyfit(u, s, 1)                # his natural drift
        trend = offset + slope * u
        mean_trend = offset + slope * 0.5
        shifts = body_plan(kind, u, trend - mean_trend, s - trend)
        ratio[body] = 2 ** (np.clip(shifts, -3, 5) / 12)
        body_end_shift = float(np.clip(body_plan(kind, 1.0, offset + slope - mean_trend, 0.0), -3, 5))

    # --- The ending: ease from where the (reshaped) body left off to the target ---
    tail_voiced = f0[k0:k1 + 1][f0[k0:k1 + 1] > 0]
    if len(tail_voiced) < 4:
        return x
    begin = np.median(tail_voiced[:5]) * 2 ** (body_end_shift / 12)
    last_good = None   # last moment the pitch actually reached the intended contour
    for k in range(k0, k1 + 1):
        if f0[k] <= 0:
            continue
        t = (k - k0) / max(1, k1 - k0)
        t = t * t * (3 - 2 * t)
        desired = begin * (target_end / begin) ** t
        r = desired / f0[k]
        if mode == "lift":
            r = max(1.0, r)
        elif mode == "settle":
            r = min(1.0, r)
        r = float(np.clip(r, 2 ** (-4 / 12), 2 ** (8 / 12)))
        ratio[k] = r
        if f0[k] * r >= 0.85 * desired:
            last_good = k

    # Fill the gaps between voiced sounds and smooth, so the melody glides
    voiced_k = np.flatnonzero(f0 > 0)
    first_change = 0 if kind != "statement" else k0
    span_k = np.arange(first_change, k1 + 1)
    ratio[span_k] = np.interp(span_k, voiced_k, ratio[voiced_k])
    ratio = np.convolve(ratio, np.ones(9) / 9, mode="same")
    ratio[:first_change] = 1.0

    result = psola(x, rate, hop, ratio)

    # A rising ending shouldn't trail off into a low creak: if the very end
    # couldn't be lifted, gently fade it out after the last good moment
    if mode in ("rise", "lift") and last_good is not None:
        cut = last_good * hop + int(rate * 0.02)
        if cut < end - int(rate * 0.03):
            fade_len = int(rate * 0.04)
            gain = np.ones(len(result))
            gain[cut:cut + fade_len] = np.linspace(1, 0, len(gain[cut:cut + fade_len]))
            gain[cut + fade_len:] = 0
            result[:end] *= gain[:end]
            result[end:] = 0
    return result


def ai_sheen(x, rate, amount):
    """
    A subtle "AI assistant" treatment: a faint, slowly drifting doubled voice
    (the slightly synthetic shimmer), a small room around it, and a little
    extra presence so the consonants are crisp. amount: 0 = off, 1 = full.
    """
    if amount <= 0 or len(x) == 0:
        return x
    n = np.arange(len(x))

    # 1. Doubling: a copy delayed 6-10 ms, drifting slowly, mixed in quietly
    delay = (0.008 + 0.002 * np.sin(2 * np.pi * 0.35 * n / rate)) * rate
    doubled = np.interp(n - delay, n, x, left=0.0)
    y = x + 0.22 * amount * doubled

    # 2. Small room: a few early reflections, like a voice from speakers in a lab
    for ms, gain in ((19, 0.10), (31, 0.08), (47, 0.06), (67, 0.045), (89, 0.03)):
        d = int(rate * ms / 1000)
        y[d:] += amount * gain * x[:-d]

    # 3. Presence: lift 2.5-6 kHz a touch, trim rumble below 90 Hz
    spec = np.fft.rfft(y)
    f = np.fft.rfftfreq(len(y), 1 / rate)
    gain = 1 + amount * 0.35 * np.exp(-((f - 4000) / 1800) ** 2)
    gain *= np.clip(f / 90, 0, 1) ** 0.5
    y = np.fft.irfft(spec * gain, len(y))

    # Keep the same loudness as the clean voice
    y *= np.sqrt(np.mean(x ** 2) / max(np.mean(y ** 2), 1e-12))
    return y.astype(np.float32)


mood_voices = build_mood_voices()
say("Ready.")  # warm up

for line in sys.stdin:
    try:
        request = json.loads(line)
        samples, rate = say(request["text"], request.get("emotion", "neutral"))
        samples = shape_intonation(samples, rate, request["text"])
        samples = ai_sheen(samples, rate, effect)
        samples = np.concatenate([samples, np.zeros(int(rate * sentence_pause), samples.dtype)])
        audio = (np.clip(samples, -1, 1) * 32767).astype(np.int16)
        sf.write(request["output_file"], audio, rate, subtype="PCM_16")
        print(request["output_file"], flush=True)
    except Exception as error:
        print(f"ERROR: {error}".replace("\n", " "), flush=True)
