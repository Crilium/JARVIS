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


def test_docked_app_follows_the_mouse_while_dragged(monkeypatch):
    """The app's box is worked out from the mouse, kept on screen like the page."""
    import ctypes
    monkeypatch.setattr(docking, "_origin", lambda: ctypes.wintypes.POINT(100, 50))
    cursor = {"x": 0, "y": 0}

    def fake_cursor(point):
        point._obj.x, point._obj.y = cursor["x"], cursor["y"]
        return 1
    monkeypatch.setattr(docking.user32, "GetCursorPos", fake_cursor)
    plan = dict(id="app_x", x=10, y=20, w=300, h=200, mx=50, my=60, scale=2,
                min_x=-10, max_x=500, min_y=-20, max_y=400, min_w=150, min_h=100)
    monkeypatch.setattr(docking, "_follow", dict(plan, mode="move"))
    cursor.update(x=100 + 2 * 80, y=50 + 2 * 70)         # mouse moved +30, +10 page px
    assert docking._followed_box(None) == (40, 30, 300, 200, 2)
    cursor.update(x=100 + 2 * -500, y=50)                # dragged far off the left edge
    assert docking._followed_box(None)[0] == 0
    monkeypatch.setattr(docking, "_follow", dict(plan, mode="resize"))
    cursor.update(x=100 + 2 * 50 - 2 * 400, y=50 + 2 * 60 + 2 * 15)
    assert docking._followed_box(None) == (10, 20, 150, 215, 2)
