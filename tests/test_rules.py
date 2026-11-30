"""Small rules: personalization, listening, settings, Claude connection, approvals."""

import pytest

from jarvis import agent, cloud, profile, settings, voice


# ---- what JARVIS calls the user ----

@pytest.mark.parametrize("call_me, expected", [
    ("sir", ["Yes, sir?", "[warm] Sir, your timer is done.", "Done. Sir, it's ready."]),
    ("ma'am", ["Yes, ma'am?", "[warm] Ma'am, your timer is done.", "Done. Ma'am, it's ready."]),
    ("Sam", ["Yes, Sam?", "[warm] Sam, your timer is done.", "Done. Sam, it's ready."]),
    ("", ["Yes?", "[warm] Your timer is done.", "Done. It's ready."]),
])
def test_personalize(monkeypatch, call_me, expected):
    monkeypatch.setattr(profile, "CALL_ME", call_me)
    lines = ["Yes, sir?", "[warm] Sir, your timer is done.", "Done. Sir, it's ready."]
    assert [profile.personalize(line) for line in lines] == expected


# ---- listening ----

@pytest.mark.parametrize("transcript, said, command, direct", [
    ("Jarvis, what time is it?", "jarvis what time is it", "what time is it", True),
    ("Hey Jarvis, open Spotify.", "hey jarvis open spotify", "open Spotify", True),
    ("What time is it, Jarvis?", "what time is it jarvis", "What time is it", True),
    ("Jarvis.", "jarvis", "", True),
    ("I was telling Jarvis earlier that it was loud.",
     "i was telling jarvis earlier that it was loud",
     "I was telling Jarvis earlier that it was loud", False),
])
def test_addressed_or_mentioned(transcript, said, command, direct):
    assert voice._split_wake(transcript, said) == (command, direct)


def test_wait_longer_when_sentence_trails_off(monkeypatch):
    monkeypatch.setattr(voice, "PAUSE_SECONDS", 0.8)
    assert voice._pause_for(["what time is it"]) == 0.8
    assert voice._pause_for(["whats the weather like and"]) > 2
    assert voice._pause_for(["can you open the"]) > 2


# ---- settings ----

def test_settings_round_trip(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "SETTINGS_FILE", str(tmp_path / "settings.json"))
    store = {"speed": 1.0, "name": "", "mode": "a"}
    monkeypatch.setattr(settings, "_registry", {})
    settings.register("speed", "", "number", lambda: store["speed"],
                      lambda v: store.__setitem__("speed", v), low=0.5, high=2)
    settings.register("name", "", "text", lambda: store["name"],
                      lambda v: store.__setitem__("name", v))
    settings.register("mode", "", "choice", lambda: store["mode"],
                      lambda v: store.__setitem__("mode", v), choices=["a", "b"])
    assert "now 1.2" in settings.change_setting("speed", "1.2")
    assert "Error" in settings.change_setting("speed", "9")
    assert "Error" in settings.change_setting("mode", "c")
    settings.change_setting("name", "  Sam   Smith ")
    store.update(speed=1.0, name="", mode="a")
    settings.load()
    assert store == {"speed": 1.2, "name": "Sam Smith", "mode": "a"}


# ---- Claude connection ----

def test_subscription_mode_never_passes_a_key(monkeypatch):
    monkeypatch.setattr(cloud, "CONNECTION", "subscription")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-not-real")
    assert "ANTHROPIC_API_KEY" not in cloud.claude_env()


def test_api_key_mode_uses_key_and_own_config(monkeypatch):
    monkeypatch.setattr(cloud, "CONNECTION", "api_key")
    monkeypatch.setattr(cloud, "get_api_key", lambda: "sk-ant-test-not-real")
    env = cloud.claude_env()
    assert env["ANTHROPIC_API_KEY"] == "sk-ant-test-not-real"
    assert env["CLAUDE_CONFIG_DIR"].startswith(profile.DATA_DIR)


def test_availability(monkeypatch):
    monkeypatch.setattr(cloud, "find_claude_code", lambda: "claude.exe")
    monkeypatch.setattr(cloud, "PRIVATE_MODE", False)
    monkeypatch.setattr(cloud, "CONNECTION", "api_key")
    monkeypatch.setattr(cloud, "get_api_key", lambda: None)
    assert not cloud.available() and "API key" in cloud.why_unavailable()
    monkeypatch.setattr(cloud, "CONNECTION", "none")
    assert not cloud.available()
    monkeypatch.setattr(cloud, "CONNECTION", "subscription")
    assert cloud.available()
    monkeypatch.setattr(cloud, "PRIVATE_MODE", True)
    assert not cloud.available()


# ---- approvals ----

def test_approval_questions():
    assert agent.approval_question("PowerShell", {"description": "List the files",
                                                  "command": "dir"})[0] == \
        "May I list the files, sir?"
    assert "send the email to bob@example.com" in agent.approval_question(
        "mcp__google__gmail_send", {"to": "bob@example.com", "subject": "Hi"})[0]
    assert agent.plan_question(["rename the photos"]) == "May I rename the photos, sir?"
    many = agent.plan_question(["a", "b", "c"])
    assert many.startswith("Here's what I'd like to do") and ", and c" in many


# ---- log file ----

def test_log_keeps_conversations_private_by_default(tmp_path, monkeypatch):
    import logging
    from jarvis import log as logfile
    path = tmp_path / "test.log"
    handler = logging.FileHandler(path, encoding="utf-8")
    logfile.log.addHandler(handler)
    logfile.log.setLevel(logging.INFO)
    try:
        monkeypatch.setattr(logfile, "LOG_CONVERSATIONS", False)
        logfile.heard("my secret plans for Tuesday")
        monkeypatch.setattr(logfile, "LOG_CONVERSATIONS", True)
        logfile.heard("what time is it")
    finally:
        logfile.log.removeHandler(handler)
        handler.close()
    text = path.read_text(encoding="utf-8")
    assert "secret" not in text and "27 characters" in text and "what time is it" in text
