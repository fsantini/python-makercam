"""The interactive drawing canvas (CONTRACTS §1, §5d, §6b).

``MakerCamCanvas`` is a ``QGraphicsView`` over a ``QGraphicsScene`` whose items
live in **document (Y-up) coordinates**; the view transform ``scale(z, -z)`` is
the ONE place Y is flipped.  The canvas never owns geometry: it renders a
:class:`~makercam.document.Document` and performs edits through the Document
API (checkpoint at gesture start, ``record=False`` while dragging, commit on
release).

Tool behaviour (port of Main.as / SceneGraph / Path.as dots / Pen.as /
Sketch.as / CutPath tab dragging):

* ``select`` — click (stroke hit test, 5 px), Shift/Ctrl toggles, rubber band
  (paths whose bbox is fully inside), drag-move of the selection (live item
  move, one undo step), arrows nudge (grid/10, Shift = grid), Delete, Esc,
  Ctrl+A.
* ``node`` — anchors / handles of selected paths; drag with snapping; handles
  of a *smooth* node move symmetrically (the opposite handle mirrors) unless
  Alt is held; Delete removes the selected node; double-click inserts one.
* ``pen`` / ``sketch`` / ``pan`` / ``tab`` — see the individual handlers.

In every tool: Space+drag and middle-drag pan, the wheel zooms about the cursor.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QLineF, QPoint, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (QBrush, QColor, QPainter, QPainterPath,
                           QPainterPathStroker, QPen, QPixmap, QPolygonF,
                           QTransform)
from PySide6.QtWidgets import (QGraphicsEllipseItem, QGraphicsItem,
                               QGraphicsPathItem, QGraphicsPixmapItem,
                               QGraphicsRectItem, QGraphicsScene, QGraphicsView)

from ..document import TabSpec
from ..geometry import nodes as gnodes
from ..geometry.path import Path
from ..geometry.pen import PenBuilder
from ..geometry.segments import CircularArc, CubicBezier, QuadBezier
from ..geometry.sketch import fit_sketch
from ..geometry.snap import collect_snap_points, snap_point
from ..geometry.vec import Vec2
from . import theme as _theme
from ..cam.tabs import closest_length, loop_length, point_at_length

TOOLS = ("select", "node", "pen", "sketch", "pan", "tab")
MIN_ZOOM, MAX_ZOOM = 0.005, 20000.0
PICK_PX = 5.0
SNAP_PX = 8.0
HINTS = {
    "select": "Click to select, drag to move, drag on empty space for a selection box. "
              "Shift/Ctrl toggles.",
    "node": "Click a path, then drag its nodes/handles. Double-click a segment to add a node, "
            "Delete removes the selected node (Alt = non-symmetric handle).",
    "pen": "Click to add points, drag for curves, Enter to finish, Esc to cancel",
    "sketch": "Drag with the mouse to draw a freehand curve",
    "pan": "Drag to pan",
    "tab": "Click a profile toolpath to add a tab, drag a tab along its path, Delete removes it",
}
CURSORS = {"select": Qt.ArrowCursor, "node": Qt.ArrowCursor, "pen": Qt.CrossCursor,
           "sketch": Qt.CrossCursor, "pan": Qt.OpenHandCursor, "tab": Qt.CrossCursor}


def _qpoint(pos) -> QPoint:
    if isinstance(pos, QPoint):
        return pos
    return QPoint(int(round(pos.x())), int(round(pos.y())))


# ---------------------------------------------------------------------------
# geometry -> QPainterPath
def _segments_qpath(segs, tol: float, closed: bool = False) -> QPainterPath:
    qp = QPainterPath()
    cur = None
    for seg in segs:
        p1, p2 = seg.p1, seg.p2
        if cur is None or abs(cur.x - p1.x) > 1e-9 or abs(cur.y - p1.y) > 1e-9:
            qp.moveTo(p1.x, p1.y)
        if isinstance(seg, CubicBezier):
            qp.cubicTo(seg.c1.x, seg.c1.y, seg.c2.x, seg.c2.y, p2.x, p2.y)
        elif isinstance(seg, QuadBezier):
            qp.quadTo(seg.c1.x, seg.c1.y, p2.x, p2.y)
        elif isinstance(seg, CircularArc):
            for ln in seg.linearize(tol):
                qp.lineTo(ln.p2.x, ln.p2.y)
        else:
            qp.lineTo(p2.x, p2.y)
        cur = p2
    if closed and not qp.isEmpty():
        qp.closeSubpath()
    return qp


def _cosmetic(color: QColor, width: float = 1.0, dashed: bool = False) -> QPen:
    pen = QPen(color, width)
    pen.setCosmetic(True)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    if dashed:
        pen.setStyle(Qt.DashLine)
    return pen


def _dist_pt_seg(px, py, ax, ay, bx, by) -> float:
    dx, dy = bx - ax, by - ay
    l2 = dx * dx + dy * dy
    t = 0.0 if l2 <= 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / l2))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


# ---------------------------------------------------------------------------
class PathItem(QGraphicsPathItem):
    """Source path.  Path is stored in LOCAL coords; pos = (docx, -docy)."""

    def __init__(self, pid: int, qpath: QPainterPath, path: Path):
        super().__init__(qpath)
        self.pid = pid
        self.setPos(path.docx, -path.docy)
        self.setAcceptedMouseButtons(Qt.NoButton)
        self.setZValue(10)


class MarkersItem(QGraphicsItem):
    """Pixel-sized squares / circles / guide lines drawn in device space."""

    def __init__(self):
        super().__init__()
        self.squares: list[tuple[float, float, bool]] = []
        self.circles: list[tuple[float, float]] = []
        self.lines: list[tuple[float, float, float, float]] = []
        self.c_node = QColor("white")
        self.c_fill = QColor("black")
        self.c_handle = QColor("blue")
        self._zoom = 1.0
        self._rect = QRectF()
        self.setAcceptedMouseButtons(Qt.NoButton)
        self.setZValue(50)

    def set_data(self, squares, circles, lines, zoom):
        self.prepareGeometryChange()
        self.squares, self.circles, self.lines, self._zoom = squares, circles, lines, zoom
        pts = [(x, y) for x, y, _ in squares] + list(circles) + \
              [(l[0], l[1]) for l in lines] + [(l[2], l[3]) for l in lines]
        if pts:
            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            m = 12.0 / max(zoom, 1e-9)
            self._rect = QRectF(min(xs) - m, min(ys) - m,
                                max(xs) - min(xs) + 2 * m, max(ys) - min(ys) + 2 * m)
        else:
            self._rect = QRectF()
        self.update()

    def set_zoom(self, zoom):
        self.set_data(self.squares, self.circles, self.lines, zoom)

    def boundingRect(self):  # noqa: N802
        return self._rect

    def paint(self, painter, option, widget=None):
        wt = painter.worldTransform()
        painter.save()
        painter.resetTransform()
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setPen(QPen(self.c_handle, 1.0))
        for x0, y0, x1, y1 in self.lines:
            painter.drawLine(wt.map(QPointF(x0, y0)), wt.map(QPointF(x1, y1)))
        for x, y in self.circles:
            painter.setPen(QPen(self.c_handle, 1.5))
            painter.setBrush(QBrush(self.c_fill))
            painter.drawEllipse(wt.map(QPointF(x, y)), 4.0, 4.0)
        for x, y, filled in self.squares:
            painter.setPen(QPen(self.c_node, 1.5))
            painter.setBrush(QBrush(self.c_node if filled else self.c_fill))
            c = wt.map(QPointF(x, y))
            painter.drawRect(QRectF(c.x() - 4, c.y() - 4, 8, 8))
        painter.restore()


class _TpRecord:
    """Graphics of one toolpath: a parent item at (docx,-docy) with children."""

    def __init__(self, tp):
        self.tp = tp
        self.root = None
        self.ribbon = None
        self.lines = None
        self.arrows = None
        self.drill = None
        self.tabs = None
        self.tab_sel = None
        self.bounds = QRectF()


# ---------------------------------------------------------------------------
class MakerCamCanvas(QGraphicsView):
    selectionChanged = Signal()
    documentEdited = Signal(str)
    cursorMoved = Signal(float, float)
    zoomChanged = Signal(float)
    toolChanged = Signal(str)
    statusMessage = Signal(str)

    def __init__(self, document=None, parent=None):
        super().__init__(parent)
        self.doc = None
        self._scene = QGraphicsScene(self)
        self.setScene(self._scene)
        self.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        self.setViewportUpdateMode(QGraphicsView.SmartViewportUpdate)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setTransformationAnchor(QGraphicsView.NoAnchor)
        self.setResizeAnchor(QGraphicsView.AnchorViewCenter)
        self.setFrameShape(QGraphicsView.NoFrame)
        self.setFocusPolicy(Qt.StrongFocus)
        self.viewport().setMouseTracking(True)
        self.setMouseTracking(True)
        self.setDragMode(QGraphicsView.NoDrag)

        self._zoom = 20.0
        self._apply_zoom_transform()
        self._update_scene_rect(QPointF(5, 5))

        self._tool = "select"
        self._show_cut_width = True
        self._show_toolpaths = True
        self._grid_visible = True
        self._highlight_tid = None
        self._world = (0.0, 0.0)
        self._fit_pending = True

        self._path_items: dict[int, PathItem] = {}
        self._tp_records: dict[int, _TpRecord] = {}
        self._hover_pid = None
        self._snap_cache = None

        # persistent overlay items
        self._markers = MarkersItem()
        self._scene.addItem(self._markers)
        self._rubber = QGraphicsRectItem()
        self._rubber.setZValue(200)
        self._rubber.setVisible(False)
        self._scene.addItem(self._rubber)
        self._preview = QGraphicsPathItem()
        self._preview.setZValue(60)
        self._scene.addItem(self._preview)
        self._bg_item = None
        self._bg_info = None
        self._sim_marker = None
        self._sim_marker_cutting = False
        self._sim_cut = QGraphicsPathItem()
        self._sim_travel = QGraphicsPathItem()
        for it in (self._sim_cut, self._sim_travel):
            it.setZValue(70)
            self._scene.addItem(it)

        # interaction state
        self._space = False
        self._pan_last = None
        self._pan_button = None
        self._drag = None
        self._press_pos = None
        self._pen: PenBuilder | None = None
        self._pen_dragging = False
        self._sketch_pts: list[tuple[float, float]] = []
        self._sel_node = None        # (pid, node index)
        self._node_cache: dict = {}
        self._tab_sel = None         # (tid, loop_idx, location)

        self.apply_theme()
        if document is not None:
            self.set_document(document)
        self._update_cursor()

    # ------------------------------------------------------------ basics
    @property
    def tool(self) -> str:
        return self._tool

    def zoom(self) -> float:
        return self._zoom

    def mouse_world_pos(self):
        return self._world

    def set_document(self, doc) -> None:
        self.doc = doc
        self._sel_node = None
        self._tab_sel = None
        self._cancel_pen()
        self.refresh()
        self._fit_pending = True
        if self.isVisible():
            self.fit_view()

    def _tol(self) -> float:
        return self.doc.tolerance if self.doc else 0.001

    def _px(self, n: float) -> float:
        return n / self._zoom

    def _col(self, name: str) -> QColor:
        return _theme.qcolor(getattr(_theme.current(), name))

    # ------------------------------------------------------------ theme
    def apply_theme(self) -> None:
        self.setBackgroundBrush(QBrush(self._col("canvas_bg")))
        self._markers.c_node = self._col("node")
        self._markers.c_fill = self._col("node_fill")
        self._markers.c_handle = self._col("handle")
        self._rubber.setPen(_cosmetic(self._col("rubberband"), 1.0))
        self._rubber.setBrush(QBrush(self._col("rubberband_fill")))
        self._preview.setPen(_cosmetic(self._col("path_selected"), 1.5))
        self._sim_cut.setPen(_cosmetic(self._col("sim_cut"), 2.0))
        self._sim_travel.setPen(_cosmetic(self._col("sim_travel"), 1.0, dashed=True))
        if self._sim_marker is not None:
            self._style_marker(self._sim_marker_cutting)
        if self.doc is not None:
            self.refresh()
        self.viewport().update()

    # ------------------------------------------------------------ view transform
    def _apply_zoom_transform(self) -> None:
        self.setTransform(QTransform(self._zoom, 0, 0, -self._zoom, 0, 0))

    def _update_scene_rect(self, center: QPointF) -> None:
        half = min(1e6, 4e8 / max(self._zoom, 1e-9))
        self.setSceneRect(QRectF(-half, -half, 2 * half, 2 * half))
        self.centerOn(center)

    def _view_center(self) -> QPointF:
        return self.mapToScene(self.viewport().rect().center())

    def set_zoom(self, z: float, anchor_view_pos=None) -> None:
        z = max(MIN_ZOOM, min(MAX_ZOOM, float(z)))
        if abs(z - self._zoom) < 1e-12 * z:
            return
        if anchor_view_pos is None:
            anchor_view_pos = self.viewport().rect().center()
        ap = _qpoint(anchor_view_pos)
        before = self.mapToScene(ap)
        center = self._view_center()
        self._zoom = z
        self._apply_zoom_transform()
        self._update_scene_rect(center)
        after = self.mapToScene(ap)
        self.centerOn(self._view_center() + (before - after))
        self._markers.set_zoom(z)
        self.zoomChanged.emit(z)
        self.viewport().update()

    def zoom_in(self) -> None:
        self.set_zoom(self._zoom * 1.25)

    def zoom_out(self) -> None:
        self.set_zoom(self._zoom / 1.25)

    def fit_view(self) -> None:
        rect = self._content_rect()
        if rect is None or (rect.width() <= 0 and rect.height() <= 0):
            rect = QRectF(0, 0, 10, 10)
        else:
            m = max(rect.width(), rect.height()) * 0.08
            rect = rect.adjusted(-m, -m, m, m)
        vw = max(self.viewport().width(), 50)
        vh = max(self.viewport().height(), 50)
        z = min(vw / max(rect.width(), 1e-9), vh / max(rect.height(), 1e-9))
        z = max(MIN_ZOOM, min(MAX_ZOOM, z))
        self._zoom = z
        self._apply_zoom_transform()
        self._update_scene_rect(rect.center())
        self._markers.set_zoom(z)
        self._fit_pending = False
        self.zoomChanged.emit(z)
        self.viewport().update()

    def _content_rect(self):
        r = None
        for it in self._path_items.values():
            b = it.path().boundingRect().translated(it.pos())
            r = b if r is None else r.united(b)
        if self._show_toolpaths:
            for rec in self._tp_records.values():
                if rec.root is not None and not rec.bounds.isNull():
                    b = rec.bounds.translated(rec.root.pos())
                    r = b if r is None else r.united(b)
        return r

    def showEvent(self, e):  # noqa: N802
        super().showEvent(e)
        if self._fit_pending:
            self.fit_view()

    def resizeEvent(self, e):  # noqa: N802
        super().resizeEvent(e)
        if self._fit_pending and self.isVisible():
            self.fit_view()

    # ------------------------------------------------------------ grid
    def set_grid_visible(self, on: bool) -> None:
        self._grid_visible = bool(on)
        self.viewport().update()

    def drawBackground(self, painter, rect):  # noqa: N802
        painter.fillRect(rect, self._col("canvas_bg"))
        if self._grid_visible and self.doc is not None:
            z = self._zoom
            s = self.doc.unit_profile.grid
            guard = 0
            while s * z < 10.0 and guard < 60:
                s *= 10.0
                guard += 1
            while s * z >= 100.0 and guard > -60:
                s /= 10.0
                guard -= 1
            # s: minor step (10..100 px); major lines every 10*s (>= 100 px)
            painter.setRenderHint(QPainter.Antialiasing, False)
            for step, name in ((s, "grid_minor"), (s * 10.0, "grid_major")):
                lines = []
                x = math.floor(rect.left() / step) * step
                while x <= rect.right() and len(lines) < 3000:
                    lines.append(QLineF(x, rect.top(), x, rect.bottom()))
                    x += step
                y = math.floor(rect.top() / step) * step
                while y <= rect.bottom() and len(lines) < 6000:
                    lines.append(QLineF(rect.left(), y, rect.right(), y))
                    y += step
                painter.setPen(_cosmetic(self._col(name), 1.0))
                painter.drawLines(lines)
            painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setPen(_cosmetic(self._col("axis_x"), 1.5))
        painter.drawLine(QLineF(rect.left(), 0, rect.right(), 0))
        painter.setPen(_cosmetic(self._col("axis_y"), 1.5))
        painter.drawLine(QLineF(0, rect.top(), 0, rect.bottom()))

    # ------------------------------------------------------------ rendering
    def refresh(self) -> None:
        """Full re-render from the document."""
        for it in self._path_items.values():
            self._scene.removeItem(it)
        self._path_items = {}
        self._snap_cache = None
        self._hover_pid = None
        if self.doc is not None:
            tol = self._tol()
            for pid, path in self.doc.items():
                it = PathItem(pid, _segments_qpath(path.segments, tol, path.closed), path)
                self._scene.addItem(it)
                self._path_items[pid] = it
        self._rebuild_toolpaths()
        self._style_all_paths()
        self._rebuild_overlay()

    def refresh_toolpaths(self) -> None:
        self._rebuild_toolpaths()

    def refresh_selection(self) -> None:
        self._style_all_paths()
        self._rebuild_overlay()

    def _path_pen(self, pid: int) -> QPen:
        doc = self.doc
        sel = pid in doc.selection
        closed = doc.get_path(pid).closed
        if pid == doc.nest_boundary_id:
            return _cosmetic(self._col("path_selected" if sel else "boundary"),
                             2.0 if sel else 1.5, dashed=True)
        if sel:
            return _cosmetic(self._col("path_selected"), 2.2)
        if pid == self._hover_pid:
            return _cosmetic(self._col("path_hover"), 1.8)
        return _cosmetic(self._col("path" if closed else "path_open"), 1.3)

    def _style_path(self, pid: int) -> None:
        it = self._path_items.get(pid)
        if it is not None and self.doc is not None and pid in self.doc._paths:
            it.setPen(self._path_pen(pid))
            it.setZValue(12 if pid in self.doc.selection else 10)

    def _style_all_paths(self) -> None:
        if self.doc is None:
            return
        for pid in self._path_items:
            self._style_path(pid)

    def set_show_cut_width(self, on: bool) -> None:
        self._show_cut_width = bool(on)
        for rec in self._tp_records.values():
            if rec.ribbon is not None:
                rec.ribbon.setVisible(self._show_cut_width)

    def set_show_toolpaths(self, on: bool) -> None:
        self._show_toolpaths = bool(on)
        for rec in self._tp_records.values():
            rec.root.setVisible(self._show_toolpaths)

    def set_highlighted_toolpath(self, tid) -> None:
        self._highlight_tid = tid
        for rec in self._tp_records.values():
            self._style_tp(rec)

    def _rebuild_toolpaths(self) -> None:
        for rec in self._tp_records.values():
            self._scene.removeItem(rec.root)
        self._tp_records = {}
        if self.doc is None:
            return
        for tp in self.doc.toolpaths:
            if not tp.visible or tp.result is None:
                continue
            self._tp_records[tp.id] = self._build_tp(tp)
        if self._tab_sel is not None and self._find_tab(self._tab_sel) is None:
            self._tab_sel = None
            for rec in self._tp_records.values():
                self._update_tab_items(rec)

    def _build_tp(self, tp) -> _TpRecord:
        cut = tp.result
        tol = self._tol()
        rec = _TpRecord(tp)
        root = QGraphicsPathItem()
        root.setPos(cut.docx, -cut.docy)
        root.setZValue(5)
        root.setAcceptedMouseButtons(Qt.NoButton)
        root.setVisible(self._show_toolpaths)
        self._scene.addItem(root)
        rec.root = root
        td = cut.tooldiameter or 0.0

        def child(z):
            it = QGraphicsPathItem(root)
            it.setZValue(z)
            it.setAcceptedMouseButtons(Qt.NoButton)
            return it

        if cut.kind == "drill":
            qp = QPainterPath()
            r = max(td / 2.0, 1e-6)
            for pt in cut.dlist:
                qp.addEllipse(QPointF(pt.x, pt.y), r, r)
                qp.moveTo(pt.x - r, pt.y)
                qp.lineTo(pt.x + r, pt.y)
                qp.moveTo(pt.x, pt.y - r)
                qp.lineTo(pt.x, pt.y + r)
            rec.drill = child(1)
            rec.drill.setPath(qp)
            rec.bounds = qp.boundingRect()
        else:
            lines = QPainterPath()
            arrows = QPainterPath()
            a = max(td * 0.5, 1e-6)
            for lp in cut.rootpath.get_children():
                if not lp.seglist:
                    continue
                lines.addPath(_segments_qpath(lp.seglist, tol))
                s0 = lp.seglist[0]
                dx, dy = s0.p2.x - s0.p1.x, s0.p2.y - s0.p1.y
                if isinstance(s0, CircularArc):
                    rx, ry = s0.p1.x - s0.center.x, s0.p1.y - s0.center.y
                    sg = 1.0 if s0.radius >= 0 else -1.0
                    dx, dy = -ry * sg, rx * sg
                elif isinstance(s0, (CubicBezier, QuadBezier)):
                    dx, dy = s0.c1.x - s0.p1.x, s0.c1.y - s0.p1.y
                ln = math.hypot(dx, dy)
                if ln > 1e-12:
                    ux, uy = dx / ln, dy / ln
                    p = s0.p1
                    arrows.addPolygon(QPolygonF([
                        QPointF(p.x + ux * a, p.y + uy * a),
                        QPointF(p.x - ux * a * 0.4 - uy * a * 0.5, p.y - uy * a * 0.4 + ux * a * 0.5),
                        QPointF(p.x - ux * a * 0.4 + uy * a * 0.5, p.y - uy * a * 0.4 - ux * a * 0.5)]))
                    arrows.closeSubpath()
            rec.bounds = lines.boundingRect()
            if td > 0:
                rec.ribbon = child(0)
                rec.ribbon.setPath(lines)
                rec.ribbon.setVisible(self._show_cut_width)
            rec.lines = child(2)
            rec.lines.setPath(lines)
            rec.arrows = child(3)
            rec.arrows.setPath(arrows)
            if tp.op == "profile":
                rec.tabs = child(4)
                rec.tab_sel = child(5)
                self._update_tab_items(rec)
        self._style_tp(rec)
        return rec

    def _style_tp(self, rec: _TpRecord) -> None:
        hl = self._highlight_tid is not None and rec.tp.id == self._highlight_tid
        td = rec.tp.result.tooldiameter or 0.0
        main = self._col("toolpath_highlight" if hl else "toolpath")
        if rec.ribbon is not None:
            if hl:
                c = QColor(self._col("toolpath_highlight"))
                c.setAlpha(80)
            else:
                c = self._col("toolpath_width")
            pen = QPen(c, td)
            pen.setCapStyle(Qt.RoundCap)
            pen.setJoinStyle(Qt.RoundJoin)
            rec.ribbon.setPen(pen)
        if rec.lines is not None:
            rec.lines.setPen(_cosmetic(main, 2.0 if hl else 1.2))
        if rec.arrows is not None:
            rec.arrows.setPen(QPen(Qt.NoPen))
            rec.arrows.setBrush(QBrush(main))
        if rec.drill is not None:
            rec.drill.setPen(_cosmetic(self._col("toolpath_highlight" if hl else "drill"),
                                       2.0 if hl else 1.3))
        if rec.tabs is not None:
            tc = self._col("tab")
            rec.tabs.setPen(_cosmetic(tc, 1.2))
            fill = QColor(tc)
            fill.setAlpha(90)
            rec.tabs.setBrush(QBrush(fill))
            sc = self._col("path_selected")
            rec.tab_sel.setPen(_cosmetic(sc, 2.0))
            sf = QColor(sc)
            sf.setAlpha(110)
            rec.tab_sel.setBrush(QBrush(sf))

    # -- tabs graphics ----------------------------------------------------
    @staticmethod
    def _tab_rect_path(loop, spec: TabSpec, td: float) -> QPainterPath:
        a, _ = point_at_length(loop, spec.location)
        b, _ = point_at_length(loop, spec.location + spec.width)
        m, _ = point_at_length(loop, spec.location + spec.width / 2)
        ang = math.degrees(math.atan2(b.y - a.y, b.x - a.x))
        length = max(math.hypot(b.x - a.x, b.y - a.y), spec.width * 0.5, 1e-9)
        h = max(td, 1e-9)
        qp = QPainterPath()
        qp.addRoundedRect(QRectF(-length / 2, -h / 2, length, h), h / 3.0, h / 3.0)
        return QTransform().translate(m.x, m.y).rotate(ang).map(qp)

    def _update_tab_items(self, rec: _TpRecord) -> None:
        if rec.tabs is None:
            return
        tp = rec.tp
        loops = tp.result.rootpath.get_children()
        td = tp.result.tooldiameter or 0.0
        allp, selp = QPainterPath(), QPainterPath()
        sel = self._tab_sel
        for idx, specs in tp.tabs.items():
            if not (0 <= idx < len(loops)):
                continue
            for spec in specs:
                qp = self._tab_rect_path(loops[idx], spec, td)
                if sel and sel[0] == tp.id and sel[1] == idx and \
                        abs(spec.location - sel[2]) < 1e-9:
                    selp.addPath(qp)
                else:
                    allp.addPath(qp)
        rec.tabs.setPath(allp)
        rec.tab_sel.setPath(selp)

    def _refresh_tab_graphics(self) -> None:
        for rec in self._tp_records.values():
            self._update_tab_items(rec)

    # ------------------------------------------------------------ node/pen overlay
    def _rebuild_overlay(self) -> None:
        squares, circles, lines = [], [], []
        self._node_cache = {}
        if self._tool == "node" and self.doc is not None:
            for pid in self.doc.selected_ids():
                path = self.doc.get_path(pid)
                ans = gnodes.anchors(path)
                hs = gnodes.handles(path)
                self._node_cache[pid] = (ans, hs)
                for n in ans:
                    squares.append((n.pos.x, n.pos.y, self._sel_node == (pid, n.index)))
                for h in hs:
                    circles.append((h.pos.x, h.pos.y))
                    lines.append((h.anchor.x, h.anchor.y, h.pos.x, h.pos.y))
        if self._tool == "pen" and self._pen is not None:
            for a in self._pen.anchors:
                squares.append((a.pos.x, a.pos.y, a is self._pen.anchors[0]))
            for anc, h in self._pen.handles():
                circles.append((h.x, h.y))
                lines.append((anc.x, anc.y, h.x, h.y))
        self._markers.set_data(squares, circles, lines, self._zoom)

    def _update_preview(self, cursor=None) -> None:
        qp = QPainterPath()
        if self._tool == "pen" and self._pen is not None:
            p = self._pen.preview_path(cursor)
            if p is not None:
                qp = _segments_qpath(p.segments, self._tol(), p.closed)
        elif self._tool == "sketch" and len(self._sketch_pts) > 1:
            qp.moveTo(*self._sketch_pts[0])
            for pt in self._sketch_pts[1:]:
                qp.lineTo(*pt)
        self._preview.setPath(qp)

    # ------------------------------------------------------------ tools
    def set_tool(self, name: str) -> None:
        if name not in TOOLS:
            raise ValueError(f"unknown tool {name!r}")
        if name == self._tool:
            return
        self._cancel_pen()
        self._sketch_pts = []
        self._drag = None
        self._rubber.setVisible(False)
        self._tool = name
        self._sel_node = None
        self._update_preview()
        self._update_cursor()
        self._rebuild_overlay()
        self.toolChanged.emit(name)
        self.statusMessage.emit(HINTS[name])

    def _update_cursor(self) -> None:
        if self._pan_last is not None:
            c = Qt.ClosedHandCursor
        elif self._space:
            c = Qt.OpenHandCursor
        else:
            c = CURSORS[self._tool]
        self.viewport().setCursor(c)

    # ------------------------------------------------------------ coordinate/snap helpers
    def _to_world(self, pos) -> Vec2:
        sp = self.mapToScene(_qpoint(pos))
        return Vec2(sp.x(), sp.y())

    def _grid_step(self):
        return self.doc.unit_profile.grid if self.doc else 1.0

    def _snap(self, p: Vec2, cache=None, enabled=True) -> Vec2:
        if self.doc is None or not enabled:
            return p
        prefs = self.doc.prefs
        grid = self._grid_step() / 10.0 if prefs.snap_to_grid else None
        pts = ()
        if prefs.snap_local:
            pts = cache if cache is not None else self._snap_points()
        if grid is None and not pts:
            return p
        q, _ = snap_point(p, grid=grid, local_points=pts, radius=self._px(SNAP_PX))
        return q

    def _snap_points(self, exclude_ids=()):
        ex = set(exclude_ids)
        if not ex and self._snap_cache is not None:
            return self._snap_cache
        pts = collect_snap_points([p for pid, p in self.doc.items() if pid not in ex])
        if not ex:
            self._snap_cache = pts
        return pts

    # ------------------------------------------------------------ picking
    def _pick_path(self, p: Vec2, pick=None):
        """Topmost path whose stroke is within ``pick`` (default 5 px) of p."""
        if self.doc is None:
            return None
        tol = self._px(PICK_PX) if pick is None else pick
        pt = QPointF(p.x, p.y)
        for pid in reversed(self.doc.path_ids()):
            it = self._path_items.get(pid)
            if it is None:
                continue
            lp = pt - it.pos()
            qp = it.path()
            if not qp.boundingRect().adjusted(-tol, -tol, tol, tol).contains(lp):
                continue
            st = QPainterPathStroker()
            st.setWidth(2 * tol)
            if st.createStroke(qp).contains(lp):
                return pid
        return None

    def _set_selection(self, ids, emit=True) -> None:
        new = set(ids)
        if new == self.doc.selection:
            return
        self.doc.set_selection(new)
        self._style_all_paths()
        self._rebuild_overlay()
        if emit:
            self.selectionChanged.emit()

    # ------------------------------------------------------------ mouse events
    def wheelEvent(self, e):  # noqa: N802
        dy = e.angleDelta().y() or e.pixelDelta().y()
        if dy:
            self.set_zoom(self._zoom * (1.0015 ** dy), e.position())
        e.accept()

    def _is_pan_gesture(self, e) -> bool:
        return (e.button() == Qt.MiddleButton or
                (e.button() == Qt.LeftButton and (self._space or self._tool == "pan")))

    def mousePressEvent(self, e):  # noqa: N802
        self.setFocus()
        if self._is_pan_gesture(e):
            self._pan_last = e.position()
            self._pan_button = e.button()
            self._update_cursor()
            e.accept()
            return
        if e.button() != Qt.LeftButton or self.doc is None:
            e.ignore()
            return
        p = self._to_world(e.position())
        self._press_pos = e.position()
        t = self._tool
        if t == "select":
            self._select_press(p, e)
        elif t == "node":
            self._node_press(p, e)
        elif t == "pen":
            self._pen_press(p, e)
        elif t == "sketch":
            self._sketch_pts = [(p.x, p.y)]
        elif t == "tab":
            self._tab_press(p, e)
        e.accept()

    def mouseMoveEvent(self, e):  # noqa: N802
        p = self._to_world(e.position())
        self._world = (p.x, p.y)
        self.cursorMoved.emit(p.x, p.y)
        if self._pan_last is not None:
            d = e.position() - self._pan_last
            self._pan_last = e.position()
            h, v = self.horizontalScrollBar(), self.verticalScrollBar()
            h.setValue(h.value() - int(round(d.x())))
            v.setValue(v.value() - int(round(d.y())))
            self.viewport().update()
            e.accept()
            return
        if self.doc is None:
            return
        t = self._tool
        down = bool(e.buttons() & Qt.LeftButton)
        if t == "select":
            self._select_move(p, e, down)
        elif t == "node":
            self._node_move(p, e, down)
        elif t == "pen":
            self._pen_move(p, e, down)
        elif t == "sketch" and down and self._sketch_pts:
            self._sketch_pts.append((p.x, p.y))
            self._update_preview()
        elif t == "tab" and down:
            self._tab_move(p, e)
        e.accept()

    def mouseReleaseEvent(self, e):  # noqa: N802
        if self._pan_last is not None and e.button() == self._pan_button:
            self._pan_last = None
            self._pan_button = None
            self._update_cursor()
            e.accept()
            return
        if e.button() != Qt.LeftButton or self.doc is None:
            return
        p = self._to_world(e.position())
        t = self._tool
        if t == "select":
            self._select_release(p, e)
        elif t == "node":
            self._node_release(p, e)
        elif t == "pen":
            self._pen_release(p, e)
        elif t == "sketch":
            self._sketch_release()
        elif t == "tab":
            self._tab_release(p, e)
        self._drag = None
        e.accept()

    def mouseDoubleClickEvent(self, e):  # noqa: N802
        if e.button() != Qt.LeftButton or self.doc is None or self._pan_last is not None:
            return
        p = self._to_world(e.position())
        if self._tool == "pen":
            self._pen_finish()
        elif self._tool == "node":
            self._node_insert(p)
        e.accept()

    def leaveEvent(self, e):  # noqa: N802
        if self._hover_pid is not None:
            old, self._hover_pid = self._hover_pid, None
            self._style_path(old)
        super().leaveEvent(e)

    def _moved_enough(self, e, px=4.0) -> bool:
        if self._press_pos is None:
            return False
        d = e.position() - self._press_pos
        return math.hypot(d.x(), d.y()) >= px

    # ------------------------------------------------------------ keyboard
    def keyPressEvent(self, e):  # noqa: N802
        k = e.key()
        if k == Qt.Key_Space:
            if not e.isAutoRepeat():
                self._space = True
                self._update_cursor()
            e.accept()
            return
        if self.doc is None:
            return super().keyPressEvent(e)
        t = self._tool
        mods = e.modifiers()
        if t == "pen" and self._pen is not None:
            if k in (Qt.Key_Return, Qt.Key_Enter):
                self._pen_finish()
                return e.accept()
            if k == Qt.Key_Escape:
                self._cancel_pen()
                return e.accept()
            if k == Qt.Key_Backspace:
                self._pen.undo_last()
                if len(self._pen) == 0:
                    self._cancel_pen()
                else:
                    self._update_preview(Vec2(*self._world))
                    self._rebuild_overlay()
                return e.accept()
        if t == "sketch" and k == Qt.Key_Escape:
            self._sketch_pts = []
            self._update_preview()
            return e.accept()
        if t == "tab":
            if k in (Qt.Key_Delete, Qt.Key_Backspace) and self._tab_sel is not None:
                self._tab_delete()
                return e.accept()
            if k == Qt.Key_Escape and self._tab_sel is not None:
                self._tab_sel = None
                self._refresh_tab_graphics()
                return e.accept()
        if t in ("select", "node"):
            if k == Qt.Key_A and mods & Qt.ControlModifier:
                self._set_selection(self.doc.path_ids())
                return e.accept()
            if k == Qt.Key_Escape:
                self._sel_node = None
                self._set_selection(())
                self._rebuild_overlay()
                return e.accept()
            if k in (Qt.Key_Delete, Qt.Key_Backspace):
                if t == "node" and self._sel_node is not None:
                    self._node_delete()
                else:
                    self._delete_selection()
                return e.accept()
            arrows = {Qt.Key_Left: (-1, 0), Qt.Key_Right: (1, 0),
                      Qt.Key_Up: (0, 1), Qt.Key_Down: (0, -1)}
            if k in arrows and self.doc.selection and t == "select":
                step = self._grid_step() * (1.0 if mods & Qt.ShiftModifier else 0.1)
                self.doc.move_paths(self.doc.selected_ids(),
                                    arrows[k][0] * step, arrows[k][1] * step)
                self.refresh()
                self.documentEdited.emit("Move")
                return e.accept()
        super().keyPressEvent(e)

    def keyReleaseEvent(self, e):  # noqa: N802
        if e.key() == Qt.Key_Space:
            if not e.isAutoRepeat():
                self._space = False
                self._update_cursor()
            return e.accept()
        super().keyReleaseEvent(e)

    def focusOutEvent(self, e):  # noqa: N802
        self._space = False
        self._update_cursor()
        super().focusOutEvent(e)

    def _delete_selection(self) -> None:
        if not self.doc.selection:
            return
        self.doc.delete_selected()
        self._sel_node = None
        self.refresh()
        self.selectionChanged.emit()
        self.documentEdited.emit("Delete")

    # ======================================================== select tool
    def _select_press(self, p: Vec2, e) -> None:
        doc = self.doc
        mods = e.modifiers() & (Qt.ShiftModifier | Qt.ControlModifier)
        pid = self._pick_path(p)
        if pid is not None:
            if mods:
                sel = set(doc.selection)
                sel.symmetric_difference_update({pid})
                self._set_selection(sel)
                self._drag = None
                return
            if pid not in doc.selection:
                self._set_selection({pid})
            ids = doc.selected_ids()
            idset = set(ids)
            self._drag = {
                "kind": "move", "start": p, "ids": ids, "started": False,
                "dx": 0.0, "dy": 0.0, "snap": None, "bbox": None,
                "items": {i: (self._path_items[i], self._path_items[i].pos())
                          for i in ids if i in self._path_items},
                "tps": [(rec.root, rec.root.pos()) for rec in self._tp_records.values()
                        if rec.tp.target_ids and set(rec.tp.target_ids) <= idset]}
            return
        self._drag = {"kind": "band", "start": p, "add": bool(mods),
                      "base": set(doc.selection), "started": False}
        if not mods:
            self._set_selection(())

    def _select_move(self, p: Vec2, e, down: bool) -> None:
        d = self._drag
        if not down or d is None:
            self._update_hover(p)
            return
        if d["kind"] == "move":
            if not d["started"]:
                if not self._moved_enough(e):
                    return
                d["started"] = True
                d["snap"] = self._snap_points(d["ids"]) if self.doc.prefs.snap_local else ()
                d["bbox"] = self.doc.bounds(d["ids"])
            dx, dy = p.x - d["start"].x, p.y - d["start"].y
            b = d["bbox"]
            if b is not None:
                refs = [(b[0], b[1]), (b[2], b[1]), (b[0], b[3]), (b[2], b[3]),
                        ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)]
                best = None
                for rx, ry in refs:
                    moved = Vec2(rx + dx, ry + dy)
                    q = self._snap(moved, cache=d["snap"])
                    adj = (q.x - moved.x, q.y - moved.y)
                    if adj != (0.0, 0.0):
                        m = math.hypot(*adj)
                        if best is None or m < best[0]:
                            best = (m, adj)
                if best is not None:
                    dx += best[1][0]
                    dy += best[1][1]
            d["dx"], d["dy"] = dx, dy
            for it, pos in d["items"].values():
                it.setPos(pos + QPointF(dx, dy))
            for root, pos in d["tps"]:
                root.setPos(pos + QPointF(dx, dy))
        elif d["kind"] == "band":
            if not d["started"]:
                if not self._moved_enough(e):
                    return
                d["started"] = True
                self._rubber.setVisible(True)
            self._rubber.setRect(
                QRectF(QPointF(d["start"].x, d["start"].y), QPointF(p.x, p.y)).normalized())

    def _select_release(self, p: Vec2, e) -> None:
        d = self._drag
        if d is None:
            return
        if d["kind"] == "move" and d["started"]:
            if d["dx"] or d["dy"]:
                self.doc.checkpoint("Move")
                self.doc.move_paths(d["ids"], d["dx"], d["dy"], record=False, regenerate=True)
                self.refresh()
                self.documentEdited.emit("Move")
            else:
                for it, pos in d["items"].values():
                    it.setPos(pos)
                for root, pos in d["tps"]:
                    root.setPos(pos)
        elif d["kind"] == "band":
            self._rubber.setVisible(False)
            if d["started"]:
                r = self._rubber.rect()
                inside = {pid for pid, it in self._path_items.items()
                          if r.contains(it.path().boundingRect().translated(it.pos()))}
                self._set_selection((d["base"] | inside) if d["add"] else inside)

    def _update_hover(self, p: Vec2) -> None:
        if self._tool not in ("select", "node") or self.doc is None:
            return
        pid = self._pick_path(p)
        if pid != self._hover_pid:
            old, self._hover_pid = self._hover_pid, pid
            if old is not None:
                self._style_path(old)
            if pid is not None:
                self._style_path(pid)

    # ======================================================== node tool
    def _node_hit(self, p: Vec2):
        r = self._px(7.0)
        best = None
        for pid, (ans, hs) in self._node_cache.items():
            for h in hs:
                dd = math.hypot(h.pos.x - p.x, h.pos.y - p.y)
                if dd <= r and (best is None or dd < best[0]):
                    best = (dd, "handle", pid, h)
            for n in ans:
                dd = math.hypot(n.pos.x - p.x, n.pos.y - p.y)
                if dd <= r and (best is None or dd <= best[0]):
                    best = (dd, "anchor", pid, n)
        return best

    def _node_press(self, p: Vec2, e) -> None:
        hit = self._node_hit(p)
        if hit is not None:
            _, kind, pid, obj = hit
            path = self.doc.get_path(pid)
            self._drag = {"kind": kind, "pid": pid, "obj": obj, "orig": path, "started": False,
                          "snap": self._snap_points([pid]) if self.doc.prefs.snap_local else (),
                          "grab": (obj.pos.x - p.x, obj.pos.y - p.y),
                          "smooth": kind == "handle" and self._handle_is_smooth(path, obj)}
            self._sel_node = (pid, obj.index) if kind == "anchor" else None
            self._rebuild_overlay()
            return
        self._sel_node = None
        self._drag = None
        mods = e.modifiers() & (Qt.ShiftModifier | Qt.ControlModifier)
        pid = self._pick_path(p)
        if pid is None:
            if not mods:
                self._set_selection(())
        elif mods:
            sel = set(self.doc.selection)
            sel.symmetric_difference_update({pid})
            self._set_selection(sel)
        else:
            self._set_selection({pid})
        self._rebuild_overlay()

    @staticmethod
    def _handle_is_smooth(path: Path, h) -> bool:
        seg = path.segments[h.segment]
        if not isinstance(seg, CubicBezier):
            return False
        anc = seg.p1 if h.which == "c1" else seg.p2
        mc = getattr(seg, h.which)
        mine = (mc.x - anc.x, mc.y - anc.y)
        for other in path.segments:
            if other is seg or not isinstance(other, CubicBezier):
                continue
            for ow, oc in (("p1", "c1"), ("p2", "c2")):
                q = getattr(other, ow)
                if math.hypot(q.x - anc.x, q.y - anc.y) <= gnodes.NODE_TOL:
                    c = getattr(other, oc)
                    ov = (c.x - anc.x, c.y - anc.y)
                    lm, lo = math.hypot(*mine), math.hypot(*ov)
                    if lm < 1e-12 or lo < 1e-12:
                        return False
                    return (mine[0] * ov[0] + mine[1] * ov[1]) / (lm * lo) < -0.9994
        return False

    def _node_move(self, p: Vec2, e, down: bool) -> None:
        d = self._drag
        if not down or d is None or d["kind"] not in ("anchor", "handle"):
            self._update_hover(p)
            return
        if not d["started"]:
            if not self._moved_enough(e):
                return
            d["started"] = True
            self.doc.checkpoint("Edit node")
        alt = bool(e.modifiers() & Qt.AltModifier)
        target = Vec2(p.x + d["grab"][0], p.y + d["grab"][1])
        target = self._snap(target, cache=d["snap"])
        if d["kind"] == "anchor":
            new = gnodes.move_anchor(d["orig"], d["obj"], target)
        else:
            new = gnodes.move_handle(d["orig"], d["obj"], target,
                                     symmetric=d["smooth"] and not alt)
        pid = d["pid"]
        self.doc.replace_path(pid, new, regenerate=False, record=False)
        self._path_items[pid].setPath(_segments_qpath(new.segments, self._tol(), new.closed))
        self._rebuild_overlay()

    def _node_release(self, p: Vec2, e) -> None:
        d = self._drag
        if d is None or d["kind"] not in ("anchor", "handle") or not d["started"]:
            return
        self.doc.paths_changed([d["pid"]])
        self._rebuild_toolpaths()
        self._snap_cache = None
        self.documentEdited.emit("Edit node")

    def _node_delete(self) -> None:
        pid, idx = self._sel_node
        self._sel_node = None
        if pid not in self.doc._paths:
            return
        path = self.doc.get_path(pid)
        ans = gnodes.anchors(path)
        if not (0 <= idx < len(ans)):
            return
        res = gnodes.delete_anchor(path, ans[idx])
        self.doc.checkpoint("Delete node")
        sel = set(self.doc.selection)
        if not res:
            self.doc.remove_path(pid)
            sel.discard(pid)
        else:
            self.doc.replace_path(pid, res[0], regenerate=False, record=False)
            if res[1:]:
                sel.update(self.doc.add_paths(res[1:], record=False, select=False))
            self.doc.paths_changed([pid])
        self.doc.selection = sel
        self.refresh()
        self.selectionChanged.emit()
        self.documentEdited.emit("Delete node")

    def _node_insert(self, p: Vec2) -> None:
        tol = self._px(PICK_PX * 1.5)
        for pid in self.doc.selected_ids():
            path = self.doc.get_path(pid)
            near = gnodes.nearest_on_path(path, p)
            if near is None or near[3] > tol or near[1] <= 1e-6 or near[1] >= 1 - 1e-6:
                continue
            new = gnodes.insert_anchor(path, near[0], near[1])
            self.doc.checkpoint("Insert node")
            self.doc.replace_path(pid, new, regenerate=True, record=False)
            self.refresh()
            self.documentEdited.emit("Insert node")
            return

    # ======================================================== pen tool
    def _cancel_pen(self) -> None:
        self._pen = None
        self._pen_dragging = False
        self._preview.setPath(QPainterPath())
        self._rebuild_overlay()

    def _pen_press(self, p: Vec2, e) -> None:
        if self._pen is None:
            self._pen = PenBuilder(close_radius=self._px(SNAP_PX))
        self._pen.close_radius = self._px(SNAP_PX)
        self._pen.drag_threshold = self._px(3.0)
        sp = p if self._pen.is_closing(p) else self._snap(p)
        closed = self._pen.press(sp)
        self._pen_dragging = not closed
        if closed:
            self._pen_finish()
            return
        self._update_preview()
        self._rebuild_overlay()

    def _pen_move(self, p: Vec2, e, down: bool) -> None:
        if self._pen is None:
            return
        if down and self._pen_dragging:
            self._pen.drag(p)
            self._update_preview()
        else:
            self._update_preview(self._snap(p))
        self._rebuild_overlay()

    def _pen_release(self, p: Vec2, e) -> None:
        if self._pen is None:
            return
        if self._pen_dragging:
            self._pen.release(p)
            self._pen_dragging = False
        self._update_preview(p)
        self._rebuild_overlay()

    def _pen_finish(self) -> None:
        pen = self._pen
        if pen is None:
            return
        path = pen.finish()
        self._cancel_pen()
        if path is None:
            return
        self.doc.add_paths([path], label="Pen")
        self.refresh()
        self.selectionChanged.emit()
        self.documentEdited.emit("Pen")

    # ======================================================== sketch tool
    def _sketch_release(self) -> None:
        pts = self._sketch_pts
        self._sketch_pts = []
        self._update_preview()
        if len(pts) < 3:
            return
        path = fit_sketch(pts, self._px(2.5))
        if path is None:
            return
        self.doc.add_paths([path], label="Sketch")
        self.refresh()
        self.selectionChanged.emit()
        self.documentEdited.emit("Sketch")

    # ======================================================== tab tool
    def _tab_toolpaths(self):
        for rec in self._tp_records.values():
            if rec.tp.op == "profile" and rec.tp.result is not None:
                yield rec

    def _find_tab(self, key):
        """key=(tid, loop_idx, location) -> (tp, specs, index) or None."""
        tid, idx, loc = key
        tp = self.doc.get_toolpath(tid) if self.doc else None
        specs = (tp.tabs.get(idx) or []) if tp else []
        if not specs:
            return None
        k = min(range(len(specs)), key=lambda i: abs(specs[i].location - loc))
        if abs(specs[k].location - loc) > 1e-6:
            return None
        return tp, specs, k

    def _tab_hit(self, p: Vec2):
        pick = self._px(PICK_PX)
        best = None
        for rec in self._tab_toolpaths():
            tp, cut = rec.tp, rec.tp.result
            lx, ly = p.x - cut.docx, p.y + cut.docy
            loops = cut.rootpath.get_children()
            for idx, specs in tp.tabs.items():
                if not (0 <= idx < len(loops)):
                    continue
                for s in specs:
                    a, _ = point_at_length(loops[idx], s.location)
                    b, _ = point_at_length(loops[idx], s.location + s.width)
                    d = _dist_pt_seg(lx, ly, a.x, a.y, b.x, b.y)
                    if d <= max(cut.tooldiameter / 2.0, pick) and (best is None or d < best[0]):
                        best = (d, tp, idx, s)
        return best

    def _tab_loop_hit(self, p: Vec2):
        pick = self._px(PICK_PX * 1.5)
        best = None
        for rec in self._tab_toolpaths():
            tp, cut = rec.tp, rec.tp.result
            q = Vec2(p.x - cut.docx, p.y + cut.docy)
            for idx, loop in enumerate(cut.rootpath.get_children()):
                if not loop.seglist:
                    continue
                s = closest_length(loop, q)
                pt, _ = point_at_length(loop, s)
                d = math.hypot(pt.x - q.x, pt.y - q.y)
                if d <= pick and (best is None or d < best[0]):
                    best = (d, tp, idx, loop, s)
        return best

    def _tab_press(self, p: Vec2, e) -> None:
        self._drag = None
        hit = self._tab_hit(p)
        if hit is not None:
            _, tp, idx, spec = hit
            self._tab_sel = (tp.id, idx, spec.location)
            self._drag = {"kind": "tab", "tid": tp.id, "idx": idx, "started": False}
            self._refresh_tab_graphics()
            return
        loop_hit = self._tab_loop_hit(p)
        if loop_hit is not None:
            _, tp, idx, loop, s = loop_hit
            width, height = tp.result.tooldiameter * 2.0, 0.25 * abs(tp.result.targetdepth)
            for specs in tp.tabs.values():
                if specs:
                    width, height = specs[0].width, specs[0].height
                    break
            length = loop_length(loop)
            width = min(width, length)
            loc = max(0.0, min(length - width, s - width / 2.0))
            specs = self._merge_tabs(list(tp.tabs.get(idx, [])) + [TabSpec(loc, width, height)],
                                     length)
            self.doc.set_tabs(tp, idx, specs)          # one undo step
            k = min(specs, key=lambda sp: abs(sp.location + sp.width / 2 - (loc + width / 2)))
            self._tab_sel = (tp.id, idx, k.location)
            self._rebuild_toolpaths()
            self.documentEdited.emit("Edit tabs")
            return
        if self._tab_sel is not None:
            self._tab_sel = None
            self._refresh_tab_graphics()

    def _tab_move(self, p: Vec2, e) -> None:
        d = self._drag
        if d is None or d["kind"] != "tab":
            return
        if not d["started"]:
            if not self._moved_enough(e):
                return
            d["started"] = True
            self.doc.checkpoint("Edit tabs")
        found = self._find_tab(self._tab_sel)
        if found is None:
            return
        tp, specs, k = found
        cut = tp.result
        loop = cut.rootpath.get_children()[d["idx"]]
        q = Vec2(p.x - cut.docx, p.y + cut.docy)
        spec = specs[k]
        loc = closest_length(loop, q) - spec.width / 2.0
        loc = max(0.0, min(max(0.0, loop_length(loop) - spec.width), loc))
        new = list(specs)
        new[k] = TabSpec(loc, spec.width, spec.height)
        self.doc.set_tabs(tp, d["idx"], new, record=False)
        self._tab_sel = (tp.id, d["idx"], loc)
        rec = self._tp_records.get(tp.id)
        if rec is not None:
            self._update_tab_items(rec)

    def _tab_release(self, p: Vec2, e) -> None:
        d = self._drag
        if d is None or d["kind"] != "tab" or not d["started"]:
            return
        found = self._find_tab(self._tab_sel)
        if found is None:
            return
        tp, specs, k = found
        loop = tp.result.rootpath.get_children()[d["idx"]]
        cur = specs[k]
        merged = self._merge_tabs(specs, loop_length(loop))
        self.doc.set_tabs(tp, d["idx"], merged, record=False)
        mid = cur.location + cur.width / 2
        best = min(merged, key=lambda s: abs(s.location + s.width / 2 - mid))
        self._tab_sel = (tp.id, d["idx"], best.location)
        self._refresh_tab_graphics()
        self.documentEdited.emit("Edit tabs")

    @staticmethod
    def _merge_tabs(specs, length: float):
        """Merge overlapping tabs (CutPath.tabUp) and clamp to the loop."""
        out: list[TabSpec] = []
        for s in sorted(specs, key=lambda s: s.location):
            w = min(s.width, length)
            loc = max(0.0, min(length - w, s.location))
            if out and loc <= out[-1].location + out[-1].width:
                last = out[-1]
                end = max(last.location + last.width, loc + w)
                out[-1] = TabSpec(last.location, min(end - last.location, length),
                                  max(last.height, s.height))
            else:
                out.append(TabSpec(loc, w, s.height))
        return out

    def _tab_delete(self) -> None:
        found = self._find_tab(self._tab_sel)
        if found is None:
            self._tab_sel = None
            return
        tp, specs, k = found
        self.doc.set_tabs(tp, self._tab_sel[1], specs[:k] + specs[k + 1:])
        self._tab_sel = None
        self._rebuild_toolpaths()
        self.documentEdited.emit("Edit tabs")

    # ======================================================== background image
    def set_background_image(self, filename, px_per_unit: float = 96.0,
                             opacity: float = 0.5, origin=(0.0, 0.0)) -> None:
        if self._bg_item is not None:
            self._scene.removeItem(self._bg_item)
            self._bg_item = None
            self._bg_info = None
        if not filename:
            self.viewport().update()
            return
        pm = QPixmap(filename)
        if pm.isNull():
            self.statusMessage.emit(f"Could not load image {filename}")
            return
        ppu = float(px_per_unit) if px_per_unit and px_per_unit > 0 else 96.0
        it = QGraphicsPixmapItem(pm)
        it.setTransformationMode(Qt.SmoothTransformation)
        it.setAcceptedMouseButtons(Qt.NoButton)
        it.setZValue(-100)
        it.setOpacity(max(0.0, min(1.0, float(opacity))))
        ox, oy = float(origin[0]), float(origin[1])
        it.setTransform(QTransform().translate(ox, oy + pm.height() / ppu)
                        .scale(1 / ppu, -1 / ppu))
        self._scene.addItem(it)
        self._bg_item = it
        self._bg_info = {"filename": filename, "px_per_unit": ppu,
                         "opacity": it.opacity(), "origin": (ox, oy)}

    def background_image(self):
        return dict(self._bg_info) if self._bg_info else None

    # ======================================================== simulation overlay
    def _style_marker(self, cutting: bool) -> None:
        m = self._sim_marker
        if cutting:
            m.setPen(_cosmetic(self._col("sim_cut"), 1.5))
            m.setBrush(QBrush(self._col("sim_cut")))
        else:
            m.setPen(_cosmetic(self._col("sim_travel"), 1.5))
            m.setBrush(QBrush(self._col("canvas_bg")))

    def set_tool_marker(self, x: float, y: float, cutting: bool) -> None:
        if self._sim_marker is None:
            m = QGraphicsEllipseItem(-5, -5, 10, 10)
            m.setFlag(QGraphicsItem.ItemIgnoresTransformations, True)
            m.setZValue(80)
            m.setAcceptedMouseButtons(Qt.NoButton)
            self._scene.addItem(m)
            self._sim_marker = m
        self._sim_marker_cutting = cutting
        self._sim_marker.setPos(x, y)
        self._style_marker(cutting)

    def set_sim_trail(self, segments) -> None:
        cut, travel = QPainterPath(), QPainterPath()
        for p0, p1, kind in segments:
            qp = travel if kind == "rapid" else cut
            qp.moveTo(p0[0], p0[1])
            qp.lineTo(p1[0], p1[1])
        self._sim_cut.setPath(cut)
        self._sim_travel.setPath(travel)

    def clear_simulation(self) -> None:
        if self._sim_marker is not None:
            self._scene.removeItem(self._sim_marker)
            self._sim_marker = None
        self._sim_cut.setPath(QPainterPath())
        self._sim_travel.setPath(QPainterPath())
