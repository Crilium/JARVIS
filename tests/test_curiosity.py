"""Curiosity: open questions, when they're ripe, and the "never ask now" rules."""

import datetime

import pytest

import main
from jarvis import cloud, curiosity, memory, routines, voice

NOON = datetime.datetime(2026, 11, 30, 12, 0)


@pytest.fixture(autouse=True)
def fresh(tmp_path, monkeypatch):
    """Empty memory, and a PC where every outside check says 'fine'."""
    monkeypatch.setattr(memory, "DB_FILE", str(tmp_path / "memory.db"))
    monkeypatch.setattr(memory, "_ready", False)
    monkeypatch.setattr(curiosity, "_ready", False)
    monkeypatch.setattr(curiosity, "PER_DAY", 1)
    monkeypatch.setattr(curiosity, "QUIET_HOURS", "21:30-09:00")
    monkeypatch.setattr(routines, "user_is_here", lambda: True)
    monkeypatch.setattr(curiosity, "screen_is_busy", lambda: False)
    monkeypatch.setattr(curiosity, "mic_in_use_by_another_app", lambda: False)
    monkeypatch.setattr(cloud, "PRIVATE_MODE", False)
    monkeypatch.setattr(voice, "MUTED", False)


def test_a_question_ripens(monkeypatch):
    curiosity.wonder("How did the interview go?", ripe_in_days=1, about="the interview")
    assert curiosity.ripe_question() is None
    tomorrow = datetime.datetime.now() + datetime.timedelta(days=1, minutes=1)
    assert curiosity.ripe_question(tomorrow)["text"] == "How did the interview go?"


def test_most_important_first():
    curiosity.wonder("Did you finish the book?", ripe_in_days=0, importance=1)
    curiosity.wonder("How is your mum feeling?", ripe_in_days=0, importance=5)
    assert "mum" in curiosity.ripe_question()["text"]


def test_not_now_snoozes_and_drop_saves_a_preference():
    curiosity.wonder("How was the trip?", ripe_in_days=0, about="the trip to Rome")
    row = curiosity.ripe_question()
    curiosity.mark_asked(row)
    assert "Snoozed" in curiosity.settle_question(f"#{row['id']}", "not_now")
    assert curiosity.ripe_question() is None                         # not again today
    curiosity.settle_question("How was the trip?", "drop")
    assert "No open questions" in curiosity.list_questions()
    assert "trip to Rome" in memory.list_memories("trip")


def test_unanswered_questions_are_retried_then_let_go():
    curiosity.wonder("How was the concert?", ripe_in_days=0)
    now = datetime.datetime.now()
    for attempt in range(curiosity.MAX_TRIES):
        row = curiosity.ripe_question(now)
        assert row, f"attempt {attempt}"
        curiosity.mark_asked(row, now)
        now += datetime.timedelta(hours=2)
        assert curiosity.ripe_question(now) is None   # no answer: asked again another day
        now += datetime.timedelta(days=curiosity.SNOOZE_DAYS, minutes=1)
    assert curiosity.ripe_question(now + datetime.timedelta(days=30)) is None


def test_good_moment():
    assert curiosity.may_ask_now(now=NOON) == (True, "")


@pytest.mark.parametrize("setup, why", [
    (lambda m: m.setattr(curiosity, "PER_DAY", 0), "off"),
    (lambda m: m.setattr(cloud, "PRIVATE_MODE", True), "private"),
    (lambda m: m.setattr(voice, "MUTED", True), "muted"),
    (lambda m: m.setattr(routines, "user_is_here", lambda: False), "away"),
    (lambda m: m.setattr(curiosity, "screen_is_busy", lambda: True), "fullscreen"),
    (lambda m: m.setattr(curiosity, "mic_in_use_by_another_app", lambda: True), "call"),
])
def test_never_ask_when(monkeypatch, setup, why):
    setup(monkeypatch)
    ok, reason = curiosity.may_ask_now(now=NOON)
    assert not ok and why in reason


def test_never_when_busy_or_something_is_waiting():
    assert not curiosity.may_ask_now(busy=True, now=NOON)[0]
    assert not curiosity.may_ask_now(events_waiting=True, now=NOON)[0]


def test_quiet_hours_cross_midnight():
    assert curiosity.in_quiet_hours(NOON.replace(hour=23))
    assert curiosity.in_quiet_hours(NOON.replace(hour=7))
    assert not curiosity.in_quiet_hours(NOON)
    assert not curiosity.may_ask_now(now=NOON.replace(hour=23))[0]


def test_spacing_and_daily_limit(monkeypatch):
    monkeypatch.setattr(curiosity, "PER_DAY", 2)
    day = (datetime.datetime.now() + datetime.timedelta(days=1)).replace(
        hour=10, minute=0, second=0, microsecond=0)        # tomorrow, all questions ripe
    curiosity.wonder("A?", ripe_in_days=0)
    curiosity.wonder("B?", ripe_in_days=0)
    curiosity.mark_asked(curiosity.ripe_question(day), day)
    assert "recently" in curiosity.may_ask_now(now=day.replace(hour=12))[1]
    assert curiosity.may_ask_now(now=day.replace(hour=14))[0]
    curiosity.mark_asked(curiosity.ripe_question(day.replace(hour=14)), day.replace(hour=14))
    assert "today" in curiosity.may_ask_now(now=day.replace(hour=20))[1]


def test_morning_briefing_carries_one_question(monkeypatch):
    monkeypatch.setattr(curiosity, "in_quiet_hours", lambda now=None: False)
    curiosity.wonder("How did the interview go?", ripe_in_days=0)
    tasks = []
    monkeypatch.setattr(main, "ask_jarvis", lambda text, **k: tasks.append(text))
    main.run_event(("routine", "morning briefing", "Brief them."))
    assert "How did the interview go?" in tasks[0]
    main.run_event(("routine", "morning briefing", "Brief them."))   # already asked today
    assert "interview" not in tasks[1]


def test_after_a_conversation_a_ripe_question_is_queued(monkeypatch):
    monkeypatch.setattr(curiosity, "in_quiet_hours", lambda now=None: False)
    while not main.events.empty():
        main.events.get_nowait()
    main.offer_question()
    assert main.events.empty()                          # nothing to ask yet
    curiosity.wonder("How is the new job?", ripe_in_days=0)
    main.offer_question()
    event = main.events.get_nowait()
    asked = []
    monkeypatch.setattr(main, "ask_jarvis", lambda text, **k: asked.append(text))
    main.run_event(event)
    assert "How is the new job?" in asked[0] and "speaking up on your own" in asked[0]
