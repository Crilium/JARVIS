"""Only one JARVIS at a time."""

import uuid

from jarvis import instance


def test_second_copy_is_refused(monkeypatch):
    monkeypatch.setattr(instance, "NAME", rf"Local\JARVIS-test-{uuid.uuid4()}")
    monkeypatch.setattr(instance, "TITLE", f"no such window {uuid.uuid4()}")
    assert not instance.already_running()      # the first copy carries on
    first = instance._mutex
    assert instance.already_running()          # a second one stops
    instance._mutex = first
