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


def test_app_sits_inside_its_frame():
    """The app fills the frame below the name bar, leaving the sides and the resize
    corner showing."""
    x, y, w, h = docking.app_box((100, 50, 800, 600), 1.0)
    assert (x, y) == (100 + docking.PAD_SIDE, 50 + docking.HEAD + docking.PAD_TOP)
    assert w == 800 - 2 * docking.PAD_SIDE
    assert y + h == 50 + 600 - docking.PAD_BOTTOM
    x2, y2, w2, h2 = docking.app_box((0, 0, 1600, 1200), 2.0)      # a 200% screen
    assert (x2, y2) == (2 * docking.PAD_SIDE, 2 * (docking.HEAD + docking.PAD_TOP))


def test_frame_picture_is_see_through_inside():
    img = docking.draw_frame(400, 300, "Chrome", 1.0)
    assert img.size == (400, 300)
    assert img.getpixel((399, 0))[3] == 0                  # the cut corner is empty
    assert img.getpixel((5, 5))[3] > 200                   # the name tab is solid


def test_snap_places_and_edges():
    free = widgets.area(1000, 800)
    assert free == (8, 56, 992, 696)
    left = widgets.spot_box(widgets.SPOTS["left"], free)
    right = widgets.spot_box(widgets.SPOTS["right"], free)
    assert left[0] == 8 and right[0] + right[2] == 992
    assert right[0] - (left[0] + left[2]) == widgets.GAP          # a small gap between halves
    assert widgets.edge_spot(2, 400, 1000, 800) == "left"
    assert widgets.edge_spot(998, 50, 1000, 800) == "top_right"
    assert widgets.edge_spot(500, 2, 1000, 800) == "full"
    assert widgets.edge_spot(500, 400, 1000, 800) is None


def test_dragged_widget_sticks_to_its_neighbour():
    free = widgets.area(1000, 800)
    other = [100, 100, 300, 200]                  # right edge at 400
    moved = widgets.snap_move([410, 110, 200, 150], [other], free)
    assert moved[0] == 400 + widgets.GAP and moved[1] == 100     # beside it, tops lined up
    far = widgets.snap_move([600, 300, 200, 150], [other], free)
    assert far == [600, 300, 200, 150]                           # nothing near: untouched
    grown = widgets.snap_resize([10, 310, 380, 150], [other], free)
    assert grown[2] == 390                                       # right edge lined up with it


def test_jarvis_moves_widgets_and_writes_notes():
    seen = _events()
    widgets.show("notes")
    widgets.set_boxes({"notes": [50, 80, 300, 200]}, [1000, 800])
    assert widgets.arrange("Notes", "left") == "Moved the Notes widget."
    place = [e for e in seen if e["action"] == "place"][-1]
    assert place["id"] == "notes" and place["box"][0] == 8
    assert "no open widget" in widgets.arrange("nothing", "left")
    assert "Places" in widgets.arrange("notes", "sideways")
    widgets.arrange("notes", width=50)
    assert widgets.boxes()["notes"][2] == 492                    # half the free width
    widgets.notes_write("milk", "replace")
    widgets.notes_write("eggs")
    assert widgets.notes_read() == "milk\neggs"
    assert seen[-1] == {"action": "refresh", "id": "notes"}
    widgets.close("all")


def test_frame_size_fits_the_app_exactly():
    """When an app won't shrink, the frame is grown from the app's size: the app
    must then fit its border exactly."""
    for s in (1.0, 1.5, 2.0):
        w, h = docking.frame_size(500, 400, s)
        assert docking.app_box((0, 0, w, h), s)[2:] == (500, 400)
