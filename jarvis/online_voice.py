"""
Online voices: JARVIS's speech made by a paid service on the internet instead of
on this PC. Two are offered:

  "fish_online" = Fish Audio (fish.audio): any voice from its library, or your own
                  cloned voice, by its voice ID. Key: fish.audio, Developers, API key.
  "elevenlabs"  = ElevenLabs (elevenlabs.io): very natural voices, by voice ID.
                  Key: elevenlabs.io, your profile, API keys.

The keys are kept in Windows Credential Manager (keyring), never in a file.
What JARVIS says is sent to that company, so in private mode nothing is sent and
Kokoro speaks instead. If the service fails (no internet, no credit), Kokoro also
takes over for that sentence.
"""

import hashlib
import os
import tempfile

from . import cloud

KEYRING_USERS = {"fish_online": "fish-audio-api-key", "elevenlabs": "elevenlabs-api-key"}
NAMES = {"fish_online": "Fish Audio", "elevenlabs": "ElevenLabs"}

# Fish Audio: the voice ID is the "reference ID" of a voice on fish.audio (empty =
# its default voice). The model is sent as a header; see docs.fish.audio.
FISH_VOICE = ""
FISH_MODEL = "s3-pro"

# ElevenLabs: "George", a warm British man, unless another voice ID is chosen.
# Flash is their fastest model, so he starts talking sooner.
ELEVEN_VOICE = "JBFqnCBsd6RMkjVDRZzb"
ELEVEN_MODEL = "eleven_flash_v2_5"

TIMEOUT = 20   # seconds to wait for the service


def get_key(engine):
    try:
        import keyring
        return keyring.get_password(cloud.KEYRING_SERVICE, KEYRING_USERS[engine])
    except Exception:
        return None


def save_key(engine, key):
    import keyring
    keyring.set_password(cloud.KEYRING_SERVICE, KEYRING_USERS[engine], key.strip())


def has_key(engine):
    return bool(get_key(engine))


def _request(engine, text, key):
    """Ask the service for an mp3 of the text. Returns the mp3's bytes."""
    import requests

    if engine == "fish_online":
        body = {"text": text, "format": "mp3"}
        if FISH_VOICE:
            body["reference_id"] = FISH_VOICE
        reply = requests.post("https://api.fish.audio/v1/tts", json=body, timeout=TIMEOUT,
                              headers={"Authorization": f"Bearer {key}", "model": FISH_MODEL})
    else:
        reply = requests.post(
            f"https://api.elevenlabs.io/v1/text-to-speech/{ELEVEN_VOICE}",
            params={"output_format": "mp3_44100_128"}, timeout=TIMEOUT,
            json={"text": text, "model_id": ELEVEN_MODEL}, headers={"xi-api-key": key})
    if reply.status_code != 200:
        raise RuntimeError(f"{NAMES[engine]} said {reply.status_code}: {reply.text[:200]}")
    return reply.content


def synthesize(engine, text):
    """Turn text into an mp3 file with the online voice. Returns the file path.
    Raises if it can't (private mode, no key, the service failed)."""
    if cloud.PRIVATE_MODE:
        raise RuntimeError("private mode: nothing is sent online")
    key = get_key(engine)
    if not key:
        raise RuntimeError(f"no {NAMES[engine]} key saved")
    voice_id = FISH_VOICE if engine == "fish_online" else ELEVEN_VOICE
    model = FISH_MODEL if engine == "fish_online" else ELEVEN_MODEL
    # Each phrase is kept, so repeated lines like "Yes, sir?" play instantly and
    # aren't paid for twice
    name = hashlib.md5(f"{engine}|{voice_id}|{model}|{text}".encode()).hexdigest()
    folder = os.path.join(tempfile.gettempdir(), "jarvis_voice_cache")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, name + ".mp3")
    if not os.path.exists(path):
        audio = _request(engine, text, key)
        with open(path + ".part", "wb") as f:
            f.write(audio)
        os.replace(path + ".part", path)
    return path
