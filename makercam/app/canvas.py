"""The QGraphicsView canvas: the ONE place the Y-flip happens (CONTRACTS §1).

Internal geometry (``makercam.geometry``) is Y-up. Qt's ``QGraphicsScene`` is
Y-down (screen convention). We apply ``scale(1, -1)`` to the *view* so that
model data can be added to the scene using its native Y-up coordinates and
still render right-side-up. Do not flip Y anywhere else in this package.

This canvas is deliberately dumb about CAM/unit state: it only knows how to
draw path-id -> geometry pairs and toolpath results handed to it, and to
report back which path ids the user clicked on. All real state lives in
:class:`makercam.document.Document`; the owning widget (``MainWindow``) is
responsible for pushing document state in and pulling selection changes out.
"""

from __future__ import annotations

from types import SimpleNamespace

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainterPath, QPen, QTransform
from PySide6.QtWidgets import QGraphicsItem, QGraphicsPathItem, QGraphicsScene, QGraphicsView

from ..geometry.path import Path
from ..geometry.segments import CircularArc
from ..cam.loops import Loop, CutResult

DEFAULT_TOLERANCE = 0.001

SOURCE_PEN = QPen(QColor(60, 140, 230), 0)
SELECTED_PEN = QPen(QColor(240, 140, 20), 0)
SELECTED_PEN.setWidthF(2.0)
SELECTED_PEN.setCosmetic(True)
TOOLPATH_PEN = QPen(QColor(40, 180, 90), 0)
DRILL_PEN = QPen(QColor(220, 60, 60), 0)
AXIS_PEN = QPen(QColor(140, 140, 140), 0)
GRID_PEN = QPen(QColor(210, 210, 210), 0)
CUTWIDTH_COLOR = QColor(40, 180, 90, 70)
HIGHLIGHT_PEN = QPen(QColor(255, 140, 0), 0)
HIGHLIGHT_PEN.setWidthF(2.5)
HIGHLIGHT_PEN.setCosmetic(True)
HIGHLIGHT_CUTWIDTH_COLOR = QColor(255, 140, 0, 110)

# Simulation (movement preview): marker + executed-trail styling.
SIM_MARKER_CUT_BRUSH = QColor(220, 30, 30)
SIM_MARKER_TRAVEL_BRUSH = QColor(255, 255, 255)
SIM_MARKER_CUT_PEN = QPen(QColor(220, 30, 30), 0)
SIM_MARKER_TRAVEL_PEN = QPen(QColor(40, 100, 220), 0)
SIM_MARKER_TRAVEL_PEN.setWidthF(1.5)
SIM_MARKER_TRAVEL_PEN.setCosmetic(True)
SIM_TRAIL_CUT_PEN = QPen(QColor(220, 30, 30), 0)
SIM_TRAIL_CUT_PEN.setWidthF(2.0)
SIM_TRAIL_CUT_PEN.setCosmetic(True)
SIM_TRAIL_TRAVEL_PEN = QPen(QColor(120, 150, 220), 0)
SIM_TRAIL_TRAVEL_PEN.setStyle(Qt.DashLine)
SIM_TRAIL_TRAVEL_PEN.setCosmetic(True)
SIM_MARKER_RADIUS = 0.06


def _path_to_qpainterpath(path: Path, tolerance: float = DEFAULT_TOLERANCE,
                           world: bool = True) -> QPainterPath:
    """Flatten a Path (source art) into a QPainterPath, in model (Y-up) coords."""
    lines = path.flatten(tolerance)
    qp = QPainterPath()
    if not lines:
        return qp
    pts = [lines[0].p1] + [ln.p2 for ln in lines]
    if world:
        pts = [path.world(p) for p in pts]
    qp.moveTo(pts[0].x, pts[0].y)
    for p in pts[1:]:
        qp.lineTo(p.x, p.y)
    if path.closed:
        qp.closeSubpath()
    return qp


def _loop_to_qpainterpath(loop: Loop, tolerance: float = DEFAULT_TOLERANCE) -> QPainterPath:
    """Flatten a toolpath Loop's seglist (Line/CircularArc, local coords)."""
    qp = QPainterPath()
    first = True
    for seg in loop.seglist:
        if isinstance(seg, CircularArc):
            sub_lines = seg.linearize(tolerance)
        else:
            sub_lines = [seg]
        for ln in sub_lines:
            if first:
                qp.moveTo(ln.p1.x, ln.p1.y)
                first = False
            qp.lineTo(ln.p2.x, ln.p2.y)
    return qp


class SourcePathItem(QGraphicsPathItem):
    """A selectable source-art path item, mapped back to its Document path id."""

    def __init__(self, qpainterpath: QPainterPath, pid: int):
        super().__init__(qpainterpath)
        self.pid = pid
        self.setFlag(QGraphicsItem.ItemIsSelectable, True)
        self.setPen(SOURCE_PEN)

    def itemChange(self, change, value):
        if change == QGraphicsItem.ItemSelectedChange:
            self.setPen(SELECTED_PEN if value else SOURCE_PEN)
        return super().itemChange(change, value)


class MakerCamCanvas(QGraphicsView):
    """Y-up model canvas with zoom/pan, selectable source art, toolpath render."""

    GRID_EXTENT_STEPS = 20

    # Emitted whenever the scene's selection changes (from a user click or a
    # programmatic setSelected call), with the list of selected path ids.
    selectionChanged = Signal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._scene = QGraphicsScene(self)
        self.setScene(self._scene)

        # The one and only Y flip in the whole app (CONTRACTS §1).
        self.setTransform(QTransform(1, 0, 0, -1, 0, 0))

        # Left button drives rubber-band selection; middle button pans
        # (implemented below, since Qt's built-in pan modes use the left button).
        self.setDragMode(QGraphicsView.RubberBandDrag)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.AnchorUnderMouse)
        self.setBackgroundBrush(QColor(250, 250, 250))

        self._panning = False
        self._pan_last = None

        self._grid_step = 1.0
        self._grid_items = []
        self._source_items: list[SourcePathItem] = []
        self._pid_to_item: dict[int, SourcePathItem] = {}
        self._toolpath_items = []
        self._tp_id_to_items: dict[int, list] = {}
        self._toolpaths_cache = []
        self._show_cut_width = True
        self._highlighted_tp_id = None

        self._sim_marker_item = None
        self._sim_trail_items: list = []

        self._suppress_selection_signal = False
        self._scene.selectionChanged.connect(self._on_scene_selection_changed)

        self._draw_grid()

    # -- grid / axes ---------------------------------------------------------
    def set_grid_step(self, step: float) -> None:
        """Update the major grid spacing (call after a unit switch)."""
        self._grid_step = step
        self._draw_grid()

    def _draw_grid(self) -> None:
        for item in self._grid_items:
            self._scene.removeItem(item)
        self._grid_items = []

        step = self._grid_step
        extent = step * self.GRID_EXTENT_STEPS
        n = self.GRID_EXTENT_STEPS
        for i in range(-n, n + 1):
            x = i * step
            pen = AXIS_PEN if i == 0 else GRID_PEN
            self._grid_items.append(self._scene.addLine(x, -extent, x, extent, pen))
            y = i * step
            pen = AXIS_PEN if i == 0 else GRID_PEN
            self._grid_items.append(self._scene.addLine(-extent, y, extent, y, pen))

    # -- source art / selection ------------------------------------------------
    def set_source_paths(self, items: list[tuple[int, Path]]) -> None:
        """Replace the displayed source SVG art with ``(pid, Path)`` pairs."""
        for item in self._source_items:
            self._scene.removeItem(item)
        self._source_items = []
        self._pid_to_item = {}

        self._suppress_selection_signal = True
        try:
            for pid, path in items:
                qp = _path_to_qpainterpath(path)
                item = SourcePathItem(qp, pid)
                self._scene.addItem(item)
                self._source_items.append(item)
                self._pid_to_item[pid] = item
        finally:
            self._suppress_selection_signal = False

    def set_selection(self, pids) -> None:
        """Programmatically select the items for ``pids`` (e.g. from Document)."""
        pids = set(pids)
        self._suppress_selection_signal = True
        try:
            for pid, item in self._pid_to_item.items():
                item.setSelected(pid in pids)
        finally:
            self._suppress_selection_signal = False

    def selected_pids(self) -> list[int]:
        return [item.pid for item in self._source_items if item.isSelected()]

    def _on_scene_selection_changed(self) -> None:
        if self._suppress_selection_signal:
            return
        self.selectionChanged.emit(self.selected_pids())

    # -- toolpaths --------------------------------------------------------------
    def clear_toolpaths(self) -> None:
        for item in self._toolpath_items:
            self._scene.removeItem(item)
        self._toolpath_items = []
        self._tp_id_to_items = {}
        self.clear_simulation()

    def _draw_cut(self, tp) -> None:
        """Render one Document Toolpath's CutResult; track items under tp.id."""
        cut = tp.result
        entries: list[tuple[object, str, QPen]] = []

        if cut.kind == "drill":
            r = max(cut.tooldiameter / 2.0, 0.02)
            for pt in cut.dlist:
                x, y = pt.x + cut.docx, pt.y - cut.docy
                circle = self._scene.addEllipse(x - r, y - r, 2 * r, 2 * r, DRILL_PEN)
                cross1 = self._scene.addLine(x - r, y, x + r, y, DRILL_PEN)
                cross2 = self._scene.addLine(x, y - r, x, y + r, DRILL_PEN)
                entries.extend([(circle, "line", DRILL_PEN), (cross1, "line", DRILL_PEN),
                                 (cross2, "line", DRILL_PEN)])
        else:
            width = getattr(tp.params, "tooldiameter", 0) or 0
            for loop in cut.rootpath.get_children():
                qp = _loop_to_qpainterpath(loop)
                if self._show_cut_width and width > 0:
                    wide_pen = QPen(CUTWIDTH_COLOR, width)
                    wide_pen.setCosmetic(False)
                    wide_item = self._scene.addPath(qp, wide_pen)
                    wide_item.setZValue(-1)
                    entries.append((wide_item, "wide", wide_pen))
                item = self._scene.addPath(qp, TOOLPATH_PEN)
                entries.append((item, "line", TOOLPATH_PEN))

        for item, _kind, _pen in entries:
            self._toolpath_items.append(item)
        self._tp_id_to_items[tp.id] = entries

    def set_toolpath(self, cut: CutResult | None) -> None:
        """Render a single CutResult (kept for callers that only have one)."""
        self.clear_toolpaths()
        if cut is None:
            return
        params = SimpleNamespace(tooldiameter=getattr(cut, "tooldiameter", 0))
        self._draw_cut(SimpleNamespace(id=-1, params=params, result=cut))

    def set_toolpaths(self, toolpaths) -> None:
        """Render every visible, generated :class:`~makercam.document.Toolpath`."""
        self._toolpaths_cache = list(toolpaths)
        self.clear_toolpaths()
        for tp in toolpaths:
            if tp.visible and tp.result is not None:
                self._draw_cut(tp)
        if self._highlighted_tp_id is not None:
            self.set_highlighted_toolpath(self._highlighted_tp_id)

    def set_show_cut_width(self, show: bool) -> None:
        """Toggle the tool-diameter-width preview stroke; re-renders immediately."""
        self._show_cut_width = show
        self.set_toolpaths(self._toolpaths_cache)

    def set_highlighted_toolpath(self, tp_id) -> None:
        """Emphasize one toolpath's items (by Document Toolpath.id), or none."""
        self._highlighted_tp_id = tp_id
        for tid, entries in self._tp_id_to_items.items():
            highlight = tp_id is not None and tid == tp_id
            for item, kind, base_pen in entries:
                if kind == "wide":
                    if highlight:
                        pen = QPen(base_pen)
                        pen.setColor(HIGHLIGHT_CUTWIDTH_COLOR)
                        item.setPen(pen)
                    else:
                        item.setPen(base_pen)
                else:
                    item.setPen(HIGHLIGHT_PEN if highlight else base_pen)

    # -- simulation (tool-movement preview) ------------------------------------
    def set_tool_marker(self, x: float, y: float, cutting: bool) -> None:
        """Draw/move the tool marker at model coords ``(x, y)``.

        Red filled circle while cutting (feed/arc); hollow blue circle while
        travelling (rapid). Added in model (Y-up) coords — the view's single
        Y-flip transform (CONTRACTS §1) takes care of the rest.
        """
        r = self._grid_step * SIM_MARKER_RADIUS
        pen = SIM_MARKER_CUT_PEN if cutting else SIM_MARKER_TRAVEL_PEN
        brush = SIM_MARKER_CUT_BRUSH if cutting else SIM_MARKER_TRAVEL_BRUSH
        if self._sim_marker_item is None:
            self._sim_marker_item = self._scene.addEllipse(x - r, y - r, 2 * r, 2 * r, pen, brush)
            self._sim_marker_item.setZValue(10)
        else:
            self._sim_marker_item.setRect(x - r, y - r, 2 * r, 2 * r)
            self._sim_marker_item.setPen(pen)
            self._sim_marker_item.setBrush(brush)

    def set_sim_trail(self, segments) -> None:
        """Replace the executed-trail rendering.

        ``segments`` is an iterable of ``(p0, p1, kind)`` with ``p0``/``p1``
        as ``(x, y)`` model-coord pairs (see ``Simulation.segments_up_to``).
        Rapids draw as a thin dashed line; feeds/arcs as a solid red line.
        """
        for item in self._sim_trail_items:
            self._scene.removeItem(item)
        self._sim_trail_items = []

        for p0, p1, kind in segments:
            pen = SIM_TRAIL_TRAVEL_PEN if kind == "rapid" else SIM_TRAIL_CUT_PEN
            item = self._scene.addLine(p0[0], p0[1], p1[0], p1[1], pen)
            item.setZValue(5)
            self._sim_trail_items.append(item)

    def clear_simulation(self) -> None:
        """Remove the tool marker and executed trail (reset/close the sim)."""
        if self._sim_marker_item is not None:
            self._scene.removeItem(self._sim_marker_item)
            self._sim_marker_item = None
        for item in self._sim_trail_items:
            self._scene.removeItem(item)
        self._sim_trail_items = []

    # -- zoom / pan -----------------------------------------------------------
    def wheelEvent(self, event) -> None:  # noqa: N802 (Qt override)
        factor = 1.25 if event.angleDelta().y() > 0 else 0.8
        self.scale(factor, factor)

    # -- middle-button panning ---------------------------------------------
    def mousePressEvent(self, event) -> None:  # noqa: N802 (Qt override)
        if event.button() == Qt.MiddleButton:
            self._panning = True
            self._pan_last = event.position()
            self.setCursor(Qt.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 (Qt override)
        if self._panning and self._pan_last is not None:
            delta = event.position() - self._pan_last
            self._pan_last = event.position()
            # scroll in view space so panning is unaffected by the Y-flip
            h = self.horizontalScrollBar()
            v = self.verticalScrollBar()
            h.setValue(h.value() - int(delta.x()))
            v.setValue(v.value() - int(delta.y()))
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 (Qt override)
        if event.button() == Qt.MiddleButton and self._panning:
            self._panning = False
            self._pan_last = None
            self.unsetCursor()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def fit_view(self) -> None:
        rect = self._scene.itemsBoundingRect()
        if self._source_items or self._toolpath_items:
            items_rect = QRectF()
            for item in self._source_items + self._toolpath_items:
                items_rect = items_rect.united(item.boundingRect().translated(item.pos()))
            if not items_rect.isEmpty():
                margin = max(items_rect.width(), items_rect.height(), 1.0) * 0.1
                items_rect.adjust(-margin, -margin, margin, margin)
                rect = items_rect
        if rect.isEmpty():
            return
        self.fitInView(rect, Qt.KeepAspectRatio)
