"""The phone app's server (jarvis/mobile.py): login, safety gates, chat, voice,
questions and notes. Uses a stand-in for JARVIS, so no brain or microphone is needed."""

import io
import json
import queue
import threading
import time
import types
import urllib.error
import urllib.request
import wave

import sys
import tempfile

import pytest

if sys.platform != "win32":                    # lets these tests run on Linux/macOS too
    from unittest import mock
    sys.modules.setdefault("winsound", mock.MagicMock())

from jarvis import mobile, voice, widgets  # noqa: E402


@pytest.fixture
def phone(monkeypatch):
    """A running server with a stand-in core, a fake password vault and temp notes.
    (A plain temporary folder, not pytest's tmp_path: on some Windows PCs pytest
    can't clean up its own temp folders and crashes at the very end.)"""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        yield from _running_server(monkeypatch, folder)


def _running_server(monkeypatch, folder):
    from pathlib import Path
    tmp_path = Path(folder)
    vault = {}
    monkeypatch.setattr(mobile, "_secret", lambda name: vault.get(name, ""))
    monkeypatch.setattr(mobile, "_save_secret", lambda name, value: vault.__setitem__(name, value))
    monkeypatch.setattr(mobile.profile, "data_file", lambda name: str(tmp_path / name))
    monkeypatch.setenv("JARVIS_NOTES_FILE", str(tmp_path / "notes.md"))
    monkeypatch.setattr(mobile, "PORT", 0)
    monkeypatch.setattr(mobile, "_guard", mobile.LoginGuard())
    monkeypatch.setattr(mobile.time, "sleep", lambda s: None)       # no wrong-password delay
    monkeypatch.setattr(mobile, "ENABLED", True)
    mobile.set_password("correct horse battery")
    core = types.SimpleNamespace(events=queue.Queue())
    mobile.start(core)
    assert mobile._server is not None
    mobile.state("idle")
    yield types.SimpleNamespace(core=core, port=mobile._server.server_address[1])
    mobile.stop()


def call(phone, method, path, body=None, token=None, host=None, headers=None, raw=None):
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    request = urllib.request.Request(
        f"http://127.0.0.1:{phone.port}{path}", data=data, method=method,
        headers={**({"Host": host} if host else {}),
                 **({"Authorization": f"Bearer {token}"} if token else {}),
                 **({"Content-Type": "application/json"} if body is not None else {}),
                 **(headers or {})})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            payload = response.read()
            kind = response.headers.get("Content-Type", "")
            return response.status, json.loads(payload) if "json" in kind else payload
    except urllib.error.HTTPError as error:
        payload = error.read()
        try:
            return error.code, json.loads(payload)
        except ValueError:
            return error.code, payload


def sign_in(phone):
    status, data = call(phone, "POST", "/api/v1/login", {"password": "correct horse battery"})
    assert status == 200
    return data["token"]


# ---------- who may get in ----------

def test_the_server_only_listens_on_this_pc(phone):
    assert mobile._server.server_address[0] == "127.0.0.1"


def test_login_needs_the_right_password(phone):
    assert call(phone, "POST", "/api/v1/login", {"password": "wrong"})[0] == 401
    assert call(phone, "POST", "/api/v1/login", {})[0] == 401
    assert sign_in(phone)


def test_everything_but_the_page_needs_a_token(phone):
    for method, path in (("GET", "/api/v1/state"), ("GET", "/api/v1/notes"),
                         ("GET", "/api/v1/events"), ("GET", "/api/v1/speech/1"),
                         ("POST", "/api/v1/chat"), ("POST", "/api/v1/voice"),
                         ("POST", "/api/v1/answer"), ("PUT", "/api/v1/notes")):
        assert call(phone, method, path, {} if method != "GET" else None)[0] == 401, path
    assert call(phone, "GET", "/api/v1/state", token="not-a-real-token")[0] == 401
    assert call(phone, "GET", "/api/v1/health")[0] == 200     # says nothing private


def test_the_password_is_only_kept_as_a_hash(phone):
    stored = mobile._secret(mobile.PASSWORD_KEY)
    assert stored.startswith("scrypt$") and "correct horse" not in stored
    token = sign_in(phone)
    assert token not in open(mobile.profile.data_file(mobile.TOKEN_FILE)).read()


def test_wrong_passwords_lock_the_login(phone):
    for _ in range(mobile.MAX_FAILED_LOGINS):
        call(phone, "POST", "/api/v1/login", {"password": "nope"})
    status, data = call(phone, "POST", "/api/v1/login", {"password": "correct horse battery"})
    assert status == 429 and data["retry_after"] > 0          # even the right one waits


def test_lockout_grows_and_a_success_resets_it():
    guard = mobile.LoginGuard()
    for _ in range(mobile.MAX_FAILED_LOGINS):
        guard.failed(now=1000)
    first = guard.wait(now=1000)
    for _ in range(mobile.MAX_FAILED_LOGINS):
        guard.failed(now=1000 + first)
    assert guard.wait(now=1000 + first) > first
    guard.succeeded()
    assert guard.wait() == 0


def test_tokens_expire_and_can_be_revoked(phone, monkeypatch):
    token = sign_in(phone)
    assert call(phone, "GET", "/api/v1/state", token=token)[0] == 200
    real = time.time()
    monkeypatch.setattr(mobile.time, "time", lambda: real + (mobile.TOKEN_DAYS + 1) * 86400)
    assert call(phone, "GET", "/api/v1/state", token=token)[0] == 401
    monkeypatch.setattr(mobile.time, "time", lambda: real)
    other = sign_in(phone)
    mobile.revoke_all()
    assert call(phone, "GET", "/api/v1/state", token=other)[0] == 401


def test_logout_ends_that_token(phone):
    token = sign_in(phone)
    assert call(phone, "POST", "/api/v1/logout", {}, token=token)[0] == 200
    assert call(phone, "GET", "/api/v1/state", token=token)[0] == 401


def test_only_our_own_names_are_answered(phone):
    assert mobile.host_allowed("localhost:8787") and mobile.host_allowed("127.0.0.1")
    assert mobile.host_allowed("my-pc.tail1234.ts.net")
    for bad in ("evil.com", "my-pc.ts.net.evil.com", "192.168.1.5:8787", "", "ts.net.evil.com"):
        assert not mobile.host_allowed(bad), bad
    assert call(phone, "GET", "/", host="evil.com")[0] == 403
    assert call(phone, "GET", "/", host="my-pc.tail1234.ts.net")[0] == 200


def test_public_internet_requests_are_refused(phone):
    """Tailscale Funnel marks requests that come from the open internet."""
    status, _ = call(phone, "GET", "/", host="my-pc.tail1234.ts.net",
                     headers={"Tailscale-Funnel-Request": "?1"})
    assert status == 403
    assert call(phone, "POST", "/api/v1/login", {"password": "correct horse battery"},
                headers={"Tailscale-Funnel-Request": "?1"})[0] == 403


def test_another_sites_page_is_refused(phone):
    assert call(phone, "POST", "/api/v1/login", {"password": "x"},
                headers={"Origin": "https://evil.example"})[0] == 403


def test_the_page_files_are_served_but_nothing_else(phone):
    status, page = call(phone, "GET", "/")
    assert status == 200 and b"JARVIS" in page
    assert call(phone, "GET", "/manifest.webmanifest")[0] == 200
    assert call(phone, "GET", "/../../main.py")[0] == 404
    assert call(phone, "GET", "/%2e%2e/%2e%2e/main.py")[0] == 404
    assert call(phone, "GET", "/nothing.html")[0] == 404


def test_the_page_has_no_inline_script_and_a_strict_policy(phone):
    request = urllib.request.Request(f"http://127.0.0.1:{phone.port}/")
    with urllib.request.urlopen(request) as response:
        body = response.read().decode()
        policy = response.headers["Content-Security-Policy"]
    assert "script-src 'self'" in policy and "frame-ancestors 'none'" in policy
    assert "<script>" not in body and " onclick=" not in body and " style=" not in body


def test_nothing_runs_while_switched_off(phone, monkeypatch):
    token = sign_in(phone)
    monkeypatch.setattr(mobile, "ENABLED", False)
    status, _ = call(phone, "POST", "/api/v1/chat", {"text": "hello"}, token=token)
    assert status == 400 and phone.core.events.empty()


# ---------- chat, voice, questions ----------

def test_a_chat_message_reaches_jarvis_as_a_mobile_event(phone):
    token = sign_in(phone)
    status, data = call(phone, "POST", "/api/v1/chat", {"text": "  what's   on today? "},
                        token=token)
    assert status == 200 and data["ok"]
    assert phone.core.events.get_nowait() == ("mobile", "what's on today?")
    assert call(phone, "POST", "/api/v1/chat", {"text": "   "}, token=token)[0] == 400
    assert call(phone, "POST", "/api/v1/chat", {"text": "x" * 5000}, token=token)[0] == 400


def test_replies_are_cleaned_before_they_reach_the_phone(phone):
    mobile.reply("[warm] Your key is sk-ant-abcdefghijklmnopqrstuvwxyz123456, sir.")
    text = [d["text"] for _, k, d in mobile._events if k == "reply"][-1]
    assert "sk-ant" not in text and "[warm]" not in text


def test_the_phone_catches_up_after_a_dropped_connection(phone):
    token = sign_in(phone)
    first = mobile._publish("state", {"value": "idle"})
    mobile.reply("one")
    mobile.reply("two")
    seen = [(n, k) for n, k, _ in mobile._events_after(first, wait=0)]
    assert [k for _, k in seen] == ["reply", "reply"]
    assert mobile._events_after(seen[-1][0], wait=0) == []
    # and the live stream starts with what was missed, then says it is up to date
    request = urllib.request.Request(f"http://127.0.0.1:{phone.port}/api/v1/events?after={first}",
                                     headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(request, timeout=10) as response:
        text = b""
        while b'"live"' not in text:
            text += response.readline() + b""
    assert b'"two"' in text and text.index(b'"one"') < text.index(b'"two"')


def wav(seconds=1.0, rate=16000, channels=1):
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as w:
        w.setnchannels(channels); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes(b"\x01\x00" * int(rate * seconds) * channels)
    return buffer.getvalue()


def test_a_recording_becomes_a_normal_request(phone, monkeypatch):
    token = sign_in(phone)
    monkeypatch.setattr(voice, "_whisper", types.SimpleNamespace(
        transcribe=lambda pcm: "Open my calendar." if len(pcm) > 16000 else ""))
    status, data = call(phone, "POST", "/api/v1/voice", token=token, raw=wav(),
                        headers={"Content-Type": "audio/wav"})
    assert status == 200 and data["text"] == "Open my calendar"
    assert phone.core.events.get_nowait() == ("mobile", "Open my calendar")


def test_bad_recordings_are_refused(phone):
    token = sign_in(phone)
    for body in (b"not audio", wav(rate=44100), wav(channels=2)):
        status, _ = call(phone, "POST", "/api/v1/voice", token=token, raw=body)
        assert status == 400
    status, data = call(phone, "POST", "/api/v1/voice", token=token, raw=wav(0.1))
    assert status == 200 and not data["ok"] and phone.core.events.empty()
    try:                          # too big: refused (or the connection is cut) unread
        status, _ = call(phone, "POST", "/api/v1/voice", token=token,
                         raw=b"x" * (mobile.MAX_AUDIO + 1))
        assert status == 400
    except urllib.error.URLError:
        pass
    assert phone.core.events.empty()


def test_spoken_replies_are_made_on_request(phone, monkeypatch):
    token = sign_in(phone)
    made = []
    monkeypatch.setattr(voice, "synthesize_for_phone",
                        lambda text: made.append(text) or (b"RIFFfake", ".wav"))
    reply_id = mobile.reply("Good morning, sir.")
    status, audio = call(phone, "GET", f"/api/v1/speech/{reply_id}", token=token)
    assert status == 200 and audio == b"RIFFfake"
    call(phone, "GET", f"/api/v1/speech/{reply_id}", token=token)
    assert len(made) == 1                                      # kept, not made twice
    assert call(phone, "GET", "/api/v1/speech/99999", token=token)[0] == 404
    monkeypatch.setattr(voice, "synthesize_for_phone", lambda t: 1 / 0)
    other = mobile.reply("Another one.")
    assert call(phone, "GET", f"/api/v1/speech/{other}", token=token)[0] == 503


def test_a_yes_no_question_is_answered_from_the_phone(phone):
    token = sign_in(phone)
    answers = []
    asking = threading.Thread(target=lambda: answers.append(
        mobile.ask("May I delete the old backup folder, sir?", "(yes/no)", timeout=10)))
    asking.start()
    while mobile._pending.get("id") is None:
        time.sleep(0.02)
    question = [d for _, k, d in mobile._events if k == "question"][-1]
    assert question["yesno"] and "backup" in question["text"]
    assert call(phone, "POST", "/api/v1/answer", {"id": question["id"] + 99, "yes": True},
                token=token)[1]["ok"] is False                  # the wrong question
    assert call(phone, "POST", "/api/v1/answer", {"id": question["id"], "yes": True},
                token=token)[1]["ok"] is True
    asking.join(5)
    assert answers == ["yes"]
    assert call(phone, "POST", "/api/v1/answer", {"id": question["id"], "yes": True},
                token=token)[1]["ok"] is False                  # already answered


def test_an_unanswered_question_counts_as_no(phone):
    assert mobile.ask("Shall I?", "(yes/no)", timeout=0.2) == ""


# ---------- notes ----------

def test_notes_can_be_read_and_saved_from_the_phone(phone):
    token = sign_in(phone)
    widgets.save_notes("buy milk")
    status, notes = call(phone, "GET", "/api/v1/notes", token=token)
    assert status == 200 and notes["text"] == "buy milk"
    status, saved = call(phone, "PUT", "/api/v1/notes",
                         {"text": "buy milk\nand eggs", "version": notes["version"]}, token=token)
    assert status == 200 and widgets.read_notes() == "buy milk\nand eggs"
    assert saved["version"] != notes["version"]


def test_notes_changed_on_the_pc_are_not_overwritten_by_an_old_copy(phone):
    token = sign_in(phone)
    widgets.save_notes("one")
    _, notes = call(phone, "GET", "/api/v1/notes", token=token)
    widgets.save_notes("one, edited at the PC")
    status, current = call(phone, "PUT", "/api/v1/notes",
                           {"text": "stale phone copy", "version": notes["version"]}, token=token)
    assert status == 409 and current["text"] == "one, edited at the PC"
    assert widgets.read_notes() == "one, edited at the PC"


# ---------- speed: the reply growing, and the voice in pieces ----------

def stream_lines(phone, token, until, after=0):
    """Read the live stream until `until` (bytes) has been seen; returns what was read."""
    request = urllib.request.Request(f"http://127.0.0.1:{phone.port}/api/v1/events?after={after}",
                                     headers={"Authorization": f"Bearer {token}"})
    text = b""
    with urllib.request.urlopen(request, timeout=10) as response:
        while until not in text:
            text += response.readline()
    return text


def test_the_reply_is_shown_growing_and_hides_the_unfinished_word(phone):
    token = sign_in(phone)
    mobile.stream_text("Good morning, sir. Your ke")
    mobile.stream_text("Good morning, sir. Your key is sk-ant-abcdefghijklmnopqrstuv")
    assert mobile._partial["text"] == "Good morning, sir. Your key is"       # last word held back
    mobile.stream_text("Good morning, sir. Your key is sk-ant-abcdefghijklmnopqrstuvwxyz123456 ok")
    assert "sk-ant" not in mobile._partial["text"]
    text = stream_lines(phone, token, b'"live"')
    assert b'"type": "partial"' in text and b"Your key is" in text
    mobile.stream_end()
    assert mobile._partial["text"] == ""


def test_a_new_partial_wakes_the_stream_and_the_finished_reply_follows(phone):
    token = sign_in(phone)
    seen, ready = [], threading.Event()

    def read():
        request = urllib.request.Request(
            f"http://127.0.0.1:{phone.port}/api/v1/events?after={mobile._next_number - 1}",
            headers={"Authorization": f"Bearer {token}"})
        with urllib.request.urlopen(request, timeout=10) as response:
            while not any(e["type"] == "reply" for e in seen):
                line = response.readline().decode()
                if '"live"' in line:
                    ready.set()
                if line.startswith("data:") and '"live"' not in line and '"state"' not in line:
                    seen.append(json.loads(line[5:]))
    reader = threading.Thread(target=read)
    reader.start()
    assert ready.wait(5)                  # the phone is connected and up to date
    mobile.stream_text("It is ten past ")
    mobile.stream_text("It is ten past three, sir. ")
    time.sleep(0.3)
    mobile.reply("It is ten past three, sir.")
    mobile.stream_end()
    reader.join(10)
    kinds = [event["type"] for event in seen]
    assert "partial" in kinds and kinds.index("reply") > kinds.index("partial")


def test_requests_are_timed_in_the_log(phone, caplog):
    import logging
    caplog.set_level(logging.INFO)
    mobile.state("idle")
    token = sign_in(phone)
    call(phone, "POST", "/api/v1/chat", {"text": "hello"}, token=token)
    mobile.state("thinking")
    mobile.stream_text("Hello there, sir. ")
    mobile.state("idle")
    lines = [r.getMessage() for r in caplog.records if "Phone app timing" in r.getMessage()]
    assert lines and "picked the request up" in lines[0] and "first words" in lines[0]


def test_a_reply_is_cut_into_pieces_of_whole_sentences():
    text = ("Good morning, sir. You have two meetings today. The first is at nine with the "
            "design team, and the second is a call with the bank at two. It might rain this "
            "afternoon, so take an umbrella.")
    parts = mobile.split_for_speech(text)
    assert len(parts) >= 2 and " ".join(parts) == text
    assert len(parts[0]) <= mobile.SPEECH_FIRST_CHARS + 60        # a short first piece
    assert all(part[-1] in ".!?" for part in parts)
    assert mobile.split_for_speech("Short.") == ["Short."] and mobile.split_for_speech("  ") == []
    long = "word, " * 200
    pieces = mobile.split_for_speech(long)
    assert len(pieces) > 3 and all(len(piece) <= mobile.SPEECH_PART_CHARS * 1.5 for piece in pieces)


def fake_voice(monkeypatch, delay=0.0, fail_on=None):
    made = []

    def synth(text):
        time.sleep(delay)
        if fail_on and fail_on in text:
            raise RuntimeError("voice broke")
        made.append(text)
        return f"AUDIO{len(made)}".encode(), ".wav"
    monkeypatch.setattr(voice, "synthesize_for_phone", synth)
    return made


LONG_REPLY = ("Good morning, sir. You have two meetings today. The first is at nine with the "
              "design team, and the second is a call with the bank at two. It might rain this "
              "afternoon, so take an umbrella.")


def test_spoken_replies_come_in_pieces_in_order(phone, monkeypatch):
    token = sign_in(phone)
    made = fake_voice(monkeypatch)
    reply_id = mobile.reply(LONG_REPLY)
    status, first = call(phone, "GET", f"/api/v1/speech/{reply_id}?part=0", token=token)
    assert status == 200 and first == b"AUDIO1"
    request = urllib.request.Request(f"http://127.0.0.1:{phone.port}/api/v1/speech/{reply_id}?part=0",
                                     headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(request) as response:
        total = int(response.headers["X-Speech-Parts"])
    assert total >= 2
    status, second = call(phone, "GET", f"/api/v1/speech/{reply_id}?part=1", token=token)
    assert status == 200 and second == b"AUDIO2"
    assert call(phone, "GET", f"/api/v1/speech/{reply_id}?part={total}", token=token)[0] == 404
    assert made[0] == mobile.split_for_speech(LONG_REPLY)[0]       # the first piece is first


def test_the_first_piece_does_not_wait_for_the_rest(phone, monkeypatch):
    token = sign_in(phone)
    fake_voice(monkeypatch, delay=0.4)
    reply_id = mobile.reply(LONG_REPLY)
    total = len(mobile.split_for_speech(LONG_REPLY))
    began = time.time()
    assert call(phone, "GET", f"/api/v1/speech/{reply_id}?part=0", token=token)[0] == 200
    assert time.time() - began < 0.4 * total - 0.2 if total > 2 else True
    assert time.time() - began < 1.5


def test_after_the_phone_uses_voice_new_replies_are_prepared_at_once(phone, monkeypatch):
    token = sign_in(phone)
    made = fake_voice(monkeypatch)
    monkeypatch.setattr(mobile, "_speech_wanted", 0.0)
    cold = mobile.reply("First reply, nobody asked for a voice yet.")
    time.sleep(0.3)
    assert made == []                                              # nothing made for no reason
    call(phone, "GET", f"/api/v1/speech/{cold}?part=0", token=token)       # the phone wants a voice
    warm = mobile.reply("Second reply, prepared before it's asked for.")
    deadline = time.time() + 3
    while len(made) < 2 and time.time() < deadline:
        time.sleep(0.05)
    assert made[-1].startswith("Second reply")
    assert call(phone, "GET", f"/api/v1/speech/{warm}?part=0", token=token)[0] == 200


def test_a_voice_failure_is_reported_and_the_text_still_works(phone, monkeypatch):
    token = sign_in(phone)
    fake_voice(monkeypatch, fail_on="Boom")
    reply_id = mobile.reply("Boom goes the voice.")
    assert call(phone, "GET", f"/api/v1/speech/{reply_id}?part=0", token=token)[0] == 503
    assert call(phone, "GET", "/api/v1/speech/99999?part=0", token=token)[0] == 404
    assert call(phone, "GET", "/api/v1/state", token=token)[0] == 200
