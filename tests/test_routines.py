"""Proactive routines: when they're due, and managing them."""

import datetime
import queue

import pytest

from jarvis import routines


@pytest.fixture
def fresh(tmp_path, monkeypatch):
    monkeypatch.setattr(routines, "ROUTINES_FILE", str(tmp_path / "routines.json"))
    monkeypatch.setattr(routines, "user_is_here", lambda: True)
    monkeypatch.setattr(routines, "google_ready", lambda: False)
    monkeypatch.setattr(routines, "PROACTIVE", True)
    events = queue.Queue()
    monkeypatch.setattr(routines, "EVENTS", events)
    return events


MON_0805 = datetime.datetime(2026, 11, 30, 8, 5)        # a Monday
BRIEFING = {"name": "b", "times": ["08:00"], "days": routines.DAYS[:5], "task": "x"}


@pytest.mark.parametrize("now, due", [
    (MON_0805, "2026-11-30 08:00"),
    (datetime.datetime(2026, 11, 30, 7, 59), None),            # not yet
    (datetime.datetime(2026, 11, 30, 11, 30), None),           # missed by over 3 hours
    (datetime.datetime(2026, 11, 29, 8, 5), None),             # Sunday: weekdays only
])
def test_due_time(now, due):
    assert routines.due_time(BRIEFING, now) == due


def test_not_twice_and_latest_time_wins():
    routine = dict(BRIEFING, times=["12:00", "16:00"])
    at = datetime.datetime(2026, 11, 30, 16, 30)
    assert routines.due_time(routine, at) == "2026-11-30 16:00"
    routine["last_run"] = "2026-11-30 16:00"
    assert routines.due_time(routine, at) is None


def test_check_queues_due_routines_once(fresh):
    assert routines.check_once(MON_0805) == ["morning briefing"]   # email check needs Google
    kind, name, task = fresh.get_nowait()
    assert kind == "routine" and name == "morning briefing" and "briefing" in task
    assert routines.check_once(MON_0805) == []                     # already done today


def test_nothing_when_user_is_away(fresh, monkeypatch):
    monkeypatch.setattr(routines, "user_is_here", lambda: False)
    assert routines.check_once(MON_0805) == []


def test_nothing_when_proactive_is_off(fresh, monkeypatch):
    monkeypatch.setattr(routines, "PROACTIVE", False)
    assert routines.check_once(MON_0805) == []


def test_manage_routines_by_name(fresh):
    assert "Added" in routines.set_routine("stretch", task="Remind me to stretch",
                                           times=["3pm"], days=["weekdays"])
    assert "15:00 weekdays" in routines.list_routines()
    assert "07:30" in routines.set_routine("morning", times=["7:30am"])   # partial name
    assert "paused" in routines.set_routine("email check", enabled=False)
    assert "Removed" in routines.remove_routine("stretch")
    assert "stretch" not in routines.list_routines()


@pytest.mark.parametrize("given, expected", [
    (["8"], ["08:00"]), (["7:30pm"], ["19:30"]), ("12:00, 16:00", ["12:00", "16:00"]),
])
def test_clean_times(given, expected):
    assert routines._clean_times(given) == expected
