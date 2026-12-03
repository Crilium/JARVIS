"""The app window's private server: safety rules, setup and settings."""

import json
import urllib.error
import urllib.request

import pytest

import main
from app.server import AppServer
from jarvis import cloud, online_voice, profile, settings


@pytest.fixture(scope="module")
def server():
    s = AppServer(main)
    s.url = s.start()
    s.start_jarvis = lambda: setattr(s, "started", True)   # don't really start JARVIS
    return s


def call(server, action, body=None, token=True, host=None):
    request = urllib.request.Request(
        server.url + f"api/{action}", data=json.dumps(body or {}).encode(), method="POST",
        headers={"Content-Type": "application/json",
                 **({"X-Jarvis-Token": server.token} if token else {}),
                 **({"Host": host} if host else {})})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.loads(response.read() or b"null")
    except urllib.error.HTTPError as error:
        return error.code, None


def get(server, path):
    try:
        with urllib.request.urlopen(server.url + path, timeout=10) as response:
            return response.status, response.read().decode(errors="replace")
    except urllib.error.HTTPError as error:
        return error.code, ""


# ---------- safety ----------

def test_api_needs_the_secret_token(server):
    assert call(server, "state", token=False)[0] == 403


def test_api_rejects_other_host_names(server):
    # A website using DNS rebinding would arrive with its own host name
    assert call(server, "state", host="evil.example")[0] == 403


def test_event_stream_needs_the_token(server):
    assert get(server, "events")[0] == 403


def test_page_gets_the_token_but_files_outside_ui_are_not_served(server):
    status, page = get(server, "")
    assert status == 200 and server.token in page
    assert get(server, "../main.py")[0] == 404
    assert get(server, "face/../jarvis/cloud.py")[0] == 404
    assert get(server, "face/ORB_LICENSE")[0] == 404


def test_unknown_actions_are_refused(server):
    assert call(server, "__init__")[0] == 404


# ---------- setup and settings ----------

def test_setup_checks_its_answers(server, monkeypatch):
    monkeypatch.setattr(profile, "NAME", "")
    assert "name" in call(server, "setup", {"name": " "})[1]["error"]
    result = call(server, "setup", {"name": "Sam", "brain": "api_key", "api_key": "nope"})[1]
    assert "API key" in result["error"]


def test_setup_saves_and_starts(server, monkeypatch):
    saved = []
    monkeypatch.setattr(cloud, "save_api_key", saved.append)
    monkeypatch.setattr(profile, "NAME", "")
    monkeypatch.setattr(cloud, "CONNECTION", "subscription")
    status, result = call(server, "setup", {"name": "Sam", "call_me": "Sam", "brain": "api_key",
                                            "api_key": "sk-ant-test-not-real", "interview": True})
    assert status == 200 and result == {"ok": True}
    assert profile.NAME == "Sam" and profile.CALL_ME == "Sam"
    assert cloud.CONNECTION == "api_key" and saved == ["sk-ant-test-not-real"]
    assert server.started and main.INTERVIEW_AT_START
    main.INTERVIEW_AT_START = False


def test_setup_saves_the_wizard_settings_only(server, monkeypatch):
    """The wizard's own settings are saved; anything else it sends is refused."""
    changed = []
    monkeypatch.setattr(settings, "change_setting", lambda n, v: changed.append((n, v)))
    monkeypatch.setattr(profile, "NAME", "")
    status, result = call(server, "setup", {
        "name": "Sam", "brain": "subscription", "learn_voice": True,
        "settings": {"ask_permission": "every_step", "pause_media": "off",
                     "phone_messages": "on", "private_mode": "on"}})
    assert result == {"ok": True}
    assert ("ask_permission", "every_step") in changed and ("pause_media", "off") in changed
    assert not any(n in ("phone_messages", "private_mode") for n, _ in changed)
    assert main.LEARN_VOICE_AT_START
    main.LEARN_VOICE_AT_START = False


def test_setup_saves_the_online_voice_key(server, monkeypatch):
    """The voice step's key goes to Credential Manager; a bad key stops setup."""
    keys = {}
    monkeypatch.setattr(online_voice, "save_key", lambda e, k: keys.update({e: k}))
    monkeypatch.setattr(settings, "change_setting", lambda n, v: None)
    monkeypatch.setattr(profile, "NAME", "")
    body = {"name": "Sam", "brain": "subscription", "settings": {"voice_engine": "elevenlabs"},
            "voice_keys": {"elevenlabs": "bad key", "fish_online": ""}}
    assert "doesn't look like" in call(server, "setup", body)[1]["error"]
    body["voice_keys"]["elevenlabs"] = "sk_0123456789abcdef0123"
    assert call(server, "setup", body)[1] == {"ok": True}
    assert keys == {"elevenlabs": "sk_0123456789abcdef0123"}        # the empty one is skipped
    assert "Unknown" in call(server, "save_voice_key", {"engine": "x", "key": "a" * 20})[1]["error"]


def test_setup_extras_says_what_this_pc_offers(server):
    extras = call(server, "setup_extras")[1]
    assert extras["google"] in ("connected", "ready", "needs_client")
    assert extras["embed_model"] and isinstance(extras["speaker_model"], bool)
    assert set(extras["voice_keys"]) == {"fish_online", "elevenlabs"}


def test_settings_are_listed_and_changed(server, monkeypatch):
    listed = call(server, "settings")[1]
    assert any(s["name"] == "voice_replies" and s["kind"] == "bool" for s in listed)
    monkeypatch.setattr(main, "SHOW_EMOTIONS", True)
    result = call(server, "set_setting", {"name": "show_moods", "value": "off"})[1]
    assert "now off" in result["message"] and main.SHOW_EMOTIONS is False


def test_typed_messages_reach_jarvis(server):
    while not main.typed.empty():
        main.typed.get_nowait()
    assert call(server, "send", {"text": "  hello   there "})[1] == {"ok": True}
    assert main.typed.get_nowait() == "hello there"


def test_mute(server):
    from jarvis import voice
    assert call(server, "mute", {"muted": True})[1] == {"muted": True} and voice.MUTED
    call(server, "mute", {"muted": False})
    assert not voice.MUTED


def test_import_voice_files_through_the_file_picker(server, tmp_path, monkeypatch):
    import wave
    from webview.util import parse_file_type
    from jarvis import fishspeech, settings
    monkeypatch.setattr(profile, "DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(fishspeech, "VOICE_SAMPLE", "")
    monkeypatch.setattr(settings, "save", lambda: None)
    recording, words = tmp_path / "me.wav", tmp_path / "me words.txt"
    with wave.open(str(recording), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(16000)
        w.writeframes(b"\0\0" * 16000 * 12)
    words.write_text("Good evening.")

    class Window:                       # stands in for pywebview's window
        def create_file_dialog(self, kind, file_types=()):
            for f in file_types:
                parse_file_type(f)      # pywebview's own check
            return [str(recording if "wav" in file_types[0] else words)]
    monkeypatch.setattr(server, "window", Window())
    status, result = call(server, "import_voice_file", {"which": "wav"})
    assert "12 s" in result["note"] and result["path"].endswith("sample.wav")
    status, result = call(server, "import_voice_file", {"which": "txt"})
    assert "ready" in result["status"], result
