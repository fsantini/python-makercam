"""Extra canvas tool tests: node deletion, handle editing, drill/pocket rendering."""

from __future__ import annotations

import os

import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402

from makercam.cam.params import CutParams  # noqa: E402
from makercam.document import Document  # noqa: E402
from makercam.geometry.segments import CubicBezier, Line  # noqa: E402
from makercam.geometry.path import Path  # noqa: E402
from makercam.geometry.vec import Vec2  # noqa: E402
from tests._helpers import square  # noqa: E402
from tests.test_canvas import Rig, app  # noqa: E402,F401


def test_node_delete_key(app):
    doc = Document("in")
    pid = doc.add_path(square(0, 0, 2))
    doc.prefs.snap_local = False
    r = Rig(doc)
    r.c.set_tool("node")
    r.click(1, 0)
    r.click(2, 2)                       # select the node (no drag)
    n_undo = len(doc._undo)
    r.key(Qt.Key_Delete)
    assert len(doc._undo) == n_undo + 1
    ids = doc.path_ids()
    assert ids and len(doc.get_path(ids[0]).segments) == 3


def test_handle_drag_symmetric(app):
    doc = Document("in")
    a, b, c = Vec2(0, 0), Vec2(4, 0), Vec2(8, 0)
    s1 = CubicBezier(a, b, Vec2(1, 2), Vec2(3, 2))      # handle c2 at (3,2)
    s2 = CubicBezier(b.clone(), c, Vec2(5, -2), Vec2(7, -2))  # c1 at (5,-2): smooth
    pid = doc.add_path(Path([s1, s2], closed=False))
    doc.prefs.snap_local = False
    r = Rig(doc)
    r.c.set_tool("node")
    r.click(0, 0)
    r.drag((3, 2), (3, 3))
    p = doc.get_path(pid)
    assert (p.segments[0].c2.x, p.segments[0].c2.y) == pytest.approx((3, 3), abs=0.05)
    assert (p.segments[1].c1.x, p.segments[1].c1.y) == pytest.approx((5, -3), abs=0.05)
    # Alt: non-symmetric
    r.drag((3, 3), (3, 2), mods=Qt.AltModifier)
    p = doc.get_path(pid)
    assert p.segments[1].c1.y == pytest.approx(-3, abs=0.05)


def test_drill_and_pocket_render(app):
    doc = Document("in")
    pid = doc.add_path(square(0, 0, 4))
    doc.generate("pocket", CutParams(tooldiameter=0.25), [pid])
    doc.generate("drill", CutParams(tooldiameter=0.25), [pid])
    r = Rig(doc)
    assert len(r.c._tp_records) == 2
    r.c.set_tool("tab")
    r.click(2, 2)           # nothing happens on a pocket / drill
    r.c.grab()
