"""How main.py answers the phone app (main.mobile_request and friends): the reply and
the approvals go back to the phone, never to the PC's speakers, and the safety rules
stay the same. (The server itself is covered by test_mobile.py.)"""

import pytest

import main
from jarvis import mobile


@pytest.fixture
def phone(monkeypatch):
    """The phone app switched on; records what JARVIS sends instead of using a server."""
    sent = []
    monkeypatch.setattr(mobile, "ready", lambda: True)
    monkeypatch.setattr(mobile, "reply", lambda text: sent.append(text))
    monkeypatch.setattr(mobile, "state", lambda name: None)
    monkeypatch.setattr(main.voice, "speak", lambda text: sent.append(("SPOKEN", text)))
    return sent


def test_a_phone_app_request_is_answered_on_the_phone(phone, monkeypatch):
    def fake_ask(text, note=""):
        assert "phone" in note and main.CHANNEL == "mobile"
        assert not main.speaking()                       # not out loud at the PC
        main.LAST_REPLY = "You have two meetings today."
    monkeypatch.setattr(main, "ask_jarvis", fake_ask)
    assert main.run_event(("mobile", "what's on today?")) == "quiet"
    assert phone == ["You have two meetings today."] and main.CHANNEL is None


def test_nothing_happens_while_the_phone_app_is_off(phone, monkeypatch):
    monkeypatch.setattr(mobile, "ready", lambda: False)
    monkeypatch.setattr(main, "ask_jarvis", lambda *a, **k: pytest.fail("must not run"))
    assert main.mobile_request("hello") == "quiet" and not phone


def test_a_failure_is_reported_to_the_phone_and_the_channel_resets(phone, monkeypatch):
    monkeypatch.setattr(main, "ask_jarvis", lambda *a, **k: 1 / 0)
    main.mobile_request("hello")
    assert "went wrong" in phone[0] and main.CHANNEL is None


def test_lines_said_during_a_phone_request_go_to_the_phone(phone, monkeypatch):
    monkeypatch.setattr(main, "CHANNEL", "mobile")
    main.say("Right away, sir.")
    assert phone == ["Right away, sir."]                 # and nothing was spoken


def test_approvals_are_asked_in_the_phone_app(phone, monkeypatch):
    monkeypatch.setattr(main, "CHANNEL", "mobile")
    asked = []
    monkeypatch.setattr(mobile, "ask", lambda q, hint="", **kw: asked.append((q, hint)) or "yes")
    assert main.confirm("May I delete the old backup folder, sir?")
    assert "delete the old backup folder" in asked[0][0] and "yes/no" in asked[0][1]
    monkeypatch.setattr(mobile, "ask", lambda q, hint="", **kw: "")      # no answer = no
    assert not main.confirm("May I send it?")


def test_cannot_be_switched_off_from_the_phone_app(monkeypatch):
    monkeypatch.setattr(main, "CHANNEL", "mobile")
    assert main.power_down_jarvis().startswith("Not done") and not main.POWERING_DOWN


def test_the_phone_app_setting_needs_a_password_first(monkeypatch):
    monkeypatch.setattr(mobile, "is_set_up", lambda: False)
    monkeypatch.setattr(mobile, "start", lambda core: None)
    main._set_phone_app(True)
    assert mobile.ENABLED is False


def test_the_phone_sees_the_reply_grow_while_it_is_written(monkeypatch):
    shown = []
    monkeypatch.setattr(mobile, "stream_text", lambda text: shown.append(text))
    monkeypatch.setattr(main, "CHANNEL", "mobile")
    reply = main.Reply()
    reply._to_phone("Good morning, ")
    reply._to_phone("sir. ")
    reply._to_phone("")                                  # nothing new: nothing sent
    assert shown == ["Good morning, ", "Good morning, sir. "]
    monkeypatch.setattr(main, "CHANNEL", None)           # at the PC: the phone sees nothing
    reply._to_phone("More.")
    assert len(shown) == 2
