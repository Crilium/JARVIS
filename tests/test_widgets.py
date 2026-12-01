"""Widgets: opening, closing, and app widgets without JARVIS's window."""

from jarvis import docking, face, widgets


def _events():
    seen = []
    face.connect(lambda event, data: event == "widget" and seen.append(data))
    return seen


def test_open_and_close_built_in_and_host_panels():
    seen = _events()
    widgets.show("clock")
    widgets.show("shopping", "Shopping", items=["milk", "eggs"], rows=[["a", "b"], "bad"])
    ids = {w["id"] for w in widgets.open_now()}
    assert {"clock", "shopping"} <= ids
    host = next(w for w in widgets.open_now() if w["id"] == "shopping")
    assert host["kind"] == "host" and host["items"] == ["milk", "eggs"]
    assert host["rows"] == [["a", "b"]]                 # malformed rows are dropped
    assert widgets.close("all") == "Closed all widgets."
    assert widgets.open_now() == []
    assert [e["action"] for e in seen].count("close") >= 2


def test_app_widget_needs_jarvis_window(monkeypatch):
    monkeypatch.setattr(docking, "OWNER", None)
    assert "only" in widgets.show_app("notepad")
    assert widgets.open_now() == []
