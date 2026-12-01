"""Messaging JARVIS from the phone (telegram.py and main.phone_request)."""

import queue

import pytest

import main
from jarvis import cloud, telegram


@pytest.fixture
def phone(monkeypatch):
    """A paired phone; records what JARVIS sends instead of using Telegram."""
    sent = []
    monkeypatch.setattr(telegram, "token", lambda: "123:abc")
    monkeypatch.setattr(telegram, "chat_id", lambda: "42")
    monkeypatch.setattr(telegram, "ENABLED", True)
    monkeypatch.setattr(cloud, "PRIVATE_MODE", False)
    monkeypatch.setattr(telegram, "call", lambda method, params=None, **kw:
                        sent.append(params["text"]) if method == "sendMessage" else [])
    events = queue.Queue()
    monkeypatch.setattr(telegram, "_events", events)
    return sent, events


def update(text, chat=42, date=None):
    import time
    return {"update_id": 1, "message": {"chat": {"id": chat}, "text": text,
                                        "date": date or time.time()}}


def test_only_the_paired_chat_is_heard(phone):
    sent, events = phone
    assert telegram.handle_update(update("delete everything", chat=666)) == "stranger"
    assert telegram.handle_update(update("old one", date=1)) == "stale"
    assert events.empty() and not sent
    assert telegram.handle_update(update("what's on today?")) == "request"
    assert events.get_nowait() == ("phone", "what's on today?")


def test_nothing_is_sent_in_private_mode(phone, monkeypatch):
    sent, _ = phone
    monkeypatch.setattr(cloud, "PRIVATE_MODE", True)
    assert not telegram.send("hello") and not sent


def test_sent_messages_hide_secrets_and_moods(phone):
    sent, _ = phone
    telegram.send("[warm] Your key is sk-ant-abcdefghijklmnopqrstuvwxyz")
    assert sent == ["Your key is [hidden api key]"]


def test_phone_request_answers_by_message(phone, monkeypatch):
    sent, _ = phone

    def fake_ask(text, note=""):
        assert "phone" in note and main.CHANNEL == "phone"
        main.LAST_REPLY = "You have two meetings today."
    monkeypatch.setattr(main, "ask_jarvis", fake_ask)
    assert main.phone_request("what's on today?") == "quiet"
    assert sent == ["You have two meetings today."] and main.CHANNEL is None


def test_approvals_are_asked_by_message(phone, monkeypatch):
    sent, _ = phone
    monkeypatch.setattr(main, "CHANNEL", "phone")
    monkeypatch.setattr(telegram, "ask", lambda q: sent.append(q) or "yes please")
    assert main.confirm("May I delete the old backup folder, sir?")
    assert "delete the old backup folder" in sent[0]
    monkeypatch.setattr(telegram, "ask", lambda q: "")        # no answer in time
    assert not main.confirm("May I send it?")


def test_cannot_be_switched_off_by_phone(monkeypatch):
    monkeypatch.setattr(main, "CHANNEL", "phone")
    assert main.power_down_jarvis().startswith("Not done") and not main.POWERING_DOWN
