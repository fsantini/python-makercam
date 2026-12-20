"""Interactive canvas tests, driven with QTest / synthesized events (offscreen)."""

from __future__ import annotations

import os

import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QPointF, QPoint as QP, Qt, QEvent  # noqa: E402
from PySide6.QtGui import QImage, QMouseEvent, QWheelEvent  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from makercam.cam.params import CutParams  # noqa: E402
from makercam.document import Document  # noqa: E402
from makercam.app import theme  # noqa: E402
from makercam.app.canvas import MakerCamCanvas  # noqa: E402
from tests._helpers import square  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


class Rig:
    def __init__(self, doc):
        self.doc = doc
        self.c = MakerCamCanvas(doc)
        self.c.resize(800, 600)
        self.c.show()
        QApplication.processEvents()
        self.c.fit_view()
        QApplication.processEvents()
        self.vp = self.c.viewport()

    def px(self, x, y) -> QPoint:
        return self.c.mapFromScene(QPointF(x, y))

    def click(self, x, y, mods=Qt.NoModifier):
        QTest.mouseClick(self.vp, Qt.LeftButton, mods, self.px(x, y))

    def drag(self, a, b, mods=Qt.NoModifier, steps=6, button=Qt.LeftButton):
        QTest.mousePress(self.vp, button, mods, self.px(*a))
        for i in range(1, steps + 1):
            t = i / steps
            pos = QPointF(self.px(a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
            ev = QMouseEvent(QEvent.MouseMove, pos, self.vp.mapToGlobal(pos), Qt.NoButton,
                             button, mods)  # QTest.mouseMove carries no buttons/modifiers
            QApplication.sendEvent(self.vp, ev)
        QTest.mouseRelease(self.vp, button, mods, self.px(*b))

    def key(self, k, mods=Qt.NoModifier):
        QTest.keyClick(self.c, k, mods)


@pytest.fixture
def rig2(app):
    doc = Document("in")
    a = doc.add_path(square(0, 0, 2))
    b = doc.add_path(square(5, 0, 2))
    return Rig(doc), a, b


def test_click_selects_and_shift_toggles(rig2):
    r, a, b = rig2
    seen = []
    r.c.selectionChanged.connect(lambda: seen.append(1))
    r.click(1, 0)                 # bottom edge of A
    assert r.doc.selection == {a}
    r.click(6, 0, Qt.ShiftModifier)
    assert r.doc.selection == {a, b}
    r.click(6, 0, Qt.ShiftModifier)
    assert r.doc.selection == {a}
    r.click(3.5, 5)               # empty
    assert r.doc.selection == set()
    assert seen
    r.click(1, 1)                 # inside the fill, not on the stroke
    assert r.doc.selection == set()


def test_rubber_band_selects_inside_only(rig2):
    r, a, b = rig2
    r.drag((-1, -1), (3, 3))
    assert r.doc.selection == {a}
    r.drag((4, -1), (8, 3), mods=Qt.ShiftModifier)
    assert r.doc.selection == {a, b}
    r.drag((-1, -1), (1.5, 3))    # does not fully contain A
    assert r.doc.selection == set()


def test_drag_move_is_one_undo_step(rig2):
    r, a, b = rig2
    r.doc.prefs.snap_local = False
    n_undo = len(r.doc._undo)
    before = r.doc.bounds([a])
    r.drag((1, 0), (2, 1.5), steps=8)
    after = r.doc.bounds([a])
    assert after[0] - before[0] == pytest.approx(1.0, abs=0.05)
    assert after[1] - before[1] == pytest.approx(1.5, abs=0.05)
    assert r.doc.bounds([b]) == pytest.approx((5, 0, 7, 2))
    assert len(r.doc._undo) == n_undo + 1
    r.doc.undo()
    assert r.doc.bounds([a]) == pytest.approx(before)


def test_nudge_delete_escape_selectall(rig2):
    r, a, b = rig2
    r.key(Qt.Key_A, Qt.ControlModifier)
    assert r.doc.selection == {a, b}
    r.key(Qt.Key_Escape)
    assert not r.doc.selection
    r.click(1, 0)
    r.key(Qt.Key_Right)
    assert r.doc.bounds([a])[0] == pytest.approx(0.1)
    r.key(Qt.Key_Up, Qt.ShiftModifier)
    assert r.doc.bounds([a])[1] == pytest.approx(1.0)
    r.key(Qt.Key_Delete)
    assert r.doc.path_ids() == [b]


def test_node_drag_changes_path(app):
    doc = Document("in")
    pid = doc.add_path(square(0, 0, 2))
    doc.prefs.snap_local = False
    r = Rig(doc)
    r.c.set_tool("node")
    assert r.c.tool == "node"
    r.click(1, 0)
    assert doc.selection == {pid}
    n_undo = len(doc._undo)
    r.drag((2, 2), (3, 3))
    b = doc.bounds([pid])
    assert b[2] == pytest.approx(3, abs=0.05) and b[3] == pytest.approx(3, abs=0.05)
    assert len(doc._undo) == n_undo + 1
    # insert a node by double-click on a segment
    nseg = len(doc.get_path(pid).segments)
    QTest.mouseDClick(r.vp, Qt.LeftButton, Qt.NoModifier, r.px(0, 1))
    assert len(doc.get_path(pid).segments) == nseg + 1


def test_pen_creates_path_with_lines_and_cubic(app):
    doc = Document("in")
    doc.prefs.snap_local = False
    r = Rig(doc)
    r.c.set_tool("pen")
    edited = []
    r.c.documentEdited.connect(edited.append)
    r.click(1, 1)
    r.click(4, 1)
    r.drag((6, 4), (8, 5))        # smooth point
    r.key(Qt.Key_Return)
    assert len(doc.path_ids()) == 1
    path = doc.get_path(doc.path_ids()[0])
    kinds = {type(s).__name__ for s in path.segments}
    assert "Line" in kinds and "CubicBezier" in kinds
    assert doc.selection == set(doc.path_ids())
    assert edited == ["Pen"]


def test_pen_closes_on_first_point(app):
    doc = Document("in")
    doc.prefs.snap_local = False
    r = Rig(doc)
    r.c.set_tool("pen")
    for pt in [(1, 1), (4, 1), (4, 4)]:
        r.click(*pt)
    r.click(1, 1)
    assert doc.get_path(doc.path_ids()[0]).closed


def test_pen_escape_cancels(app):
    doc = Document("in")
    r = Rig(doc)
    r.c.set_tool("pen")
    r.click(1, 1)
    r.click(3, 3)
    r.key(Qt.Key_Escape)
    r.key(Qt.Key_Return)
    assert doc.path_ids() == []


def test_sketch_creates_path(app):
    doc = Document("in")
    r = Rig(doc)
    r.c.set_tool("sketch")
    QTest.mousePress(r.vp, Qt.LeftButton, Qt.NoModifier, r.px(1, 1))
    import math
    for i in range(1, 40):
        t = i / 39
        QTest.mouseMove(r.vp, r.px(1 + 6 * t, 1 + 2 * math.sin(t * 3)))
    QTest.mouseRelease(r.vp, Qt.LeftButton, Qt.NoModifier, r.px(7, 1.3))
    assert len(doc.path_ids()) == 1
    assert doc.selection == set(doc.path_ids())


def _profile_doc():
    doc = Document("in")
    pid = doc.add_path(square(0, 0, 4))
    tp = doc.generate("profile", CutParams(tooldiameter=0.25, targetdepth=-0.2), [pid])
    return doc, tp


def test_tab_add_drag_delete(app):
    doc, tp = _profile_doc()
    r = Rig(doc)
    r.c.set_tool("tab")
    loop = tp.result.rootpath.get_children()[0]
    xs = [s.p1.x for s in loop.seglist] + [s.p2.x for s in loop.seglist]
    ys = [s.p1.y for s in loop.seglist] + [s.p2.y for s in loop.seglist]
    x0, y0, x1 = min(xs), min(ys), max(xs)
    # click on the bottom edge of the toolpath loop -> adds a tab
    r.click((x0 + x1) / 2, y0)
    specs = tp.tabs[0]
    assert len(specs) == 1
    loc = specs[0].location
    # drag it to the right along the loop
    r.drag(((x0 + x1) / 2, y0), ((x0 + x1) / 2 + 1.0, y0))
    assert tp.tabs[0][0].location == pytest.approx(loc + 1.0, abs=0.1)
    r.key(Qt.Key_Delete)
    assert not tp.tabs.get(0)


def test_tab_drag_merge(app):
    doc, tp = _profile_doc()
    from makercam.document import TabSpec
    doc.set_tabs(tp, 0, [TabSpec(1.0, 0.5, 0.1), TabSpec(3.0, 0.5, 0.1)])
    r = Rig(doc)
    r.c.set_tool("tab")
    loop = tp.result.rootpath.get_children()[0]
    from makercam.cam.tabs import point_at_length
    a, _ = point_at_length(loop, 3.25)
    b, _ = point_at_length(loop, 1.25)
    n_undo = len(doc._undo)
    r.drag((a.x + tp.result.docx, a.y - tp.result.docy), (b.x + tp.result.docx, b.y - tp.result.docy))
    assert len(tp.tabs[0]) == 1
    assert len(doc._undo) == n_undo + 1


def test_wheel_zoom_and_view_api(rig2):
    r, a, b = rig2
    z0 = r.c.zoom()
    zs = []
    r.c.zoomChanged.connect(zs.append)
    ev = QWheelEvent(QPointF(400, 300), QPointF(400, 300), QPoint(0, 0), QPoint(0, 120),
                     Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
    QApplication.sendEvent(r.vp, ev)
    assert r.c.zoom() > z0 and zs
    r.c.zoom_out()
    r.c.zoom_in()
    r.c.fit_view()
    # everything is visible after fit
    for pt in [(0, 0), (7, 2)]:
        assert r.c.viewport().rect().contains(r.px(*pt))
    # zoom about the cursor keeps the world point under it
    p = r.c.mapToScene(QPoint(100, 100))
    r.c.set_zoom(r.c.zoom() * 2, QPoint(100, 100))
    q = r.c.mapToScene(QPoint(100, 100))
    assert (p - q).manhattanLength() * r.c.zoom() < 2.0  # sub-pixel (scrollbars are integers)


def test_fit_view_empty_and_pan(app):
    r = Rig(Document("mm"))
    r.c.fit_view()
    assert r.c.zoom() > 0
    c0 = r.c.mapToScene(QPoint(0, 0))
    r.drag((0, 0), (1, 1), button=Qt.MiddleButton)
    c1 = r.c.mapToScene(QPoint(0, 0))
    assert c0 != c1
    r.c.set_tool("pan")
    r.drag((2, 2), (3, 3))
    assert r.c.mapToScene(QPoint(0, 0)) != c1


def test_space_pan(rig2):
    r, a, b = rig2
    c0 = r.c.mapToScene(QPoint(0, 0))
    QTest.keyPress(r.c, Qt.Key_Space)
    r.drag((1, 1), (2, 2))
    QTest.keyRelease(r.c, Qt.Key_Space)
    assert r.c.mapToScene(QPoint(0, 0)) != c0
    assert not r.doc.selection


def test_theme_switch_and_toolpaths(app):
    doc, tp = _profile_doc()
    d2 = doc.generate("drill", CutParams(tooldiameter=0.1), [doc.path_ids()[0]]) if False else None
    r = Rig(doc)
    r.c.set_highlighted_toolpath(tp.id)
    r.c.set_show_cut_width(False)
    r.c.set_show_toolpaths(False)
    r.c.set_show_toolpaths(True)
    r.c.set_grid_visible(False)
    r.c.set_grid_visible(True)
    prev = theme.current()
    try:
        for name in ("light", "dark", "light"):
            theme.apply(app, name)
            r.c.apply_theme()
            r.c.grab()
    finally:
        theme.apply(app, prev.name)
        r.c.apply_theme()
    tp.visible = False
    r.c.refresh()
    assert not r.c._tp_records
    doc.set_nest_boundary(doc.path_ids()[0])
    r.c.refresh()
    r.c.grab()


def test_background_image(tmp_path, app):
    img = QImage(40, 20, QImage.Format_RGB32)
    img.fill(0xFF3366)
    f = str(tmp_path / "bg.png")
    assert img.save(f)
    r = Rig(Document("in"))
    r.c.set_background_image(f, 10.0, 0.4, origin=(1.0, 2.0))
    info = r.c.background_image()
    assert info["filename"] == f and info["px_per_unit"] == 10.0
    assert info["opacity"] == pytest.approx(0.4) and info["origin"] == (1.0, 2.0)
    # 40x20 px at 10 px/unit = 4x2 units, bottom-left at (1, 2)
    rect = r.c._bg_item.sceneBoundingRect()
    assert (rect.left(), rect.bottom(), rect.right(), rect.top()) == pytest.approx((1, 4, 5, 2)) or \
        (rect.left(), rect.top(), rect.right(), rect.bottom()) == pytest.approx((1, 2, 5, 4))
    r.c.grab()
    r.c.set_background_image(None)
    assert r.c.background_image() is None


def test_simulation_overlay(rig2):
    r, a, b = rig2
    r.c.set_tool_marker(1, 1, True)
    r.c.set_tool_marker(2, 2, False)
    r.c.set_sim_trail([((0, 0), (1, 1), "feed"), ((1, 1), (2, 2), "rapid")])
    r.c.grab()
    r.c.clear_simulation()
    assert r.c._sim_marker is None


def test_tool_signals_and_hints(rig2):
    r, a, b = rig2
    tools, msgs = [], []
    r.c.toolChanged.connect(tools.append)
    r.c.statusMessage.connect(msgs.append)
    for t in ("pen", "sketch", "pan", "tab", "node", "select"):
        r.c.set_tool(t)
    assert tools == ["pen", "sketch", "pan", "tab", "node", "select"]
    assert any("Enter" in m for m in msgs)
    with pytest.raises(ValueError):
        r.c.set_tool("nope")


def test_cursor_moved_and_world_pos(rig2):
    r, a, b = rig2
    got = []
    r.c.cursorMoved.connect(lambda x, y: got.append((x, y)))
    QTest.mouseMove(r.vp, r.px(3, 4))
    QTest.mouseMove(r.vp, r.px(3, 4) + QPoint(1, 1))
    assert got
    x, y = r.c.mouse_world_pos()
    assert x == pytest.approx(3, abs=0.1) and y == pytest.approx(4, abs=0.1)


def test_many_paths_performance(app):
    import time
    doc = Document("in")
    for i in range(1500):
        doc.add_path(square((i % 50) * 1.2, (i // 50) * 1.2, 1.0))
    t = time.time()
    r = Rig(doc)
    r.c.refresh_selection()
    r.click(0.5, 0)
    assert time.time() - t < 10
