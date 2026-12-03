"""Online voices (Fish Audio, ElevenLabs): what is sent, and Kokoro stepping in."""

import requests

from jarvis import cloud, online_voice, voice


class _Reply:
    status_code = 200
    content = b"mp3 bytes"
    text = ""


def _fake_post(sent):
    def post(url, **kw):
        sent.append((url, kw))
        return _Reply()
    return post


def test_each_service_gets_its_key_voice_and_text(monkeypatch, tmp_path):
    monkeypatch.setattr(online_voice.tempfile, "gettempdir", lambda: str(tmp_path))
    monkeypatch.setattr(online_voice, "get_key", lambda e: "secret-key")
    monkeypatch.setattr(online_voice, "FISH_VOICE", "abc123")
    sent = []
    monkeypatch.setattr(requests, "post", _fake_post(sent))
    path = online_voice.synthesize("fish_online", "Good evening.")
    assert open(path, "rb").read() == b"mp3 bytes"
    url, kw = sent[-1]
    assert url == "https://api.fish.audio/v1/tts"
    assert kw["headers"]["Authorization"] == "Bearer secret-key"
    assert kw["json"] == {"text": "Good evening.", "format": "mp3", "reference_id": "abc123"}
    online_voice.synthesize("elevenlabs", "Good evening.")
    url, kw = sent[-1]
    assert url.endswith("/v1/text-to-speech/" + online_voice.ELEVEN_VOICE)
    assert kw["headers"] == {"xi-api-key": "secret-key"} and kw["json"]["text"] == "Good evening."
    online_voice.synthesize("elevenlabs", "Good evening.")
    assert len(sent) == 2                                # said before: not paid for twice


def test_nothing_is_sent_in_private_mode_or_without_a_key(monkeypatch):
    sent = []
    monkeypatch.setattr(requests, "post", _fake_post(sent))
    monkeypatch.setattr(online_voice, "get_key", lambda e: None)
    for private in (True, False):
        monkeypatch.setattr(cloud, "PRIVATE_MODE", private)
        try:
            online_voice.synthesize("elevenlabs", "Hello.")
            assert False, "should have refused"
        except RuntimeError:
            pass
    assert sent == []


def test_kokoro_speaks_when_the_online_voice_fails(monkeypatch):
    monkeypatch.setattr(voice, "TTS_ENGINE", "elevenlabs")
    monkeypatch.setattr(voice, "_kokoro_broken", False)
    def fail(engine, text):
        raise RuntimeError("no internet")
    monkeypatch.setattr(online_voice, "synthesize", fail)
    monkeypatch.setattr(voice._kokoro, "synthesize", lambda text, emotion="neutral": "kokoro.wav")
    assert voice._synthesize("Hello.") == "kokoro.wav"
