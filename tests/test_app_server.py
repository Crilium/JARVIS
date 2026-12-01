"""The app window's private server: safety rules, setup and settings."""

import json
import urllib.error
import urllib.request

import pytest

import main
from app.server import AppServer
from jarvis import cloud, profile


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
