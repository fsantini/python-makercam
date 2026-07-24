"""The QGraphicsView canvas: the ONE place the Y-flip happens (CONTRACTS §1).

Internal geometry (``makercam.geometry``) is Y-up. Qt's ``QGraphicsScene`` is
Y-down (screen convention). We apply ``scale(1, -1)`` to the *view* so that
model data can be added to the scene using its native Y-up coordinates and
still render right-side-up. Do not flip Y anywhere else in this package.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainterPath, QPen, QTransform
from PySide6.QtWidgets import QGraphicsScene, QGraphicsView

from ..geometry.path import Path
from ..geometry.segments import CircularArc
from ..geometry.vec import Vec2
from ..cam.loops import Loop, CutResult

DEFAULT_TOLERANCE = 0.001

SOURCE_PEN = QPen(QColor(60, 140, 230), 0)
TOOLPATH_PEN = QPen(QColor(40, 180, 90), 0)
DRILL_PEN = QPen(QColor(220, 60, 60), 0)
AXIS_PEN = QPen(QColor(140, 140, 140), 0)
GRID_PEN = QPen(QColor(210, 210, 210), 0)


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


class MakerCamCanvas(QGraphicsView):
    """Y-up model canvas with zoom/pan and source-art + toolpath rendering."""

    GRID_STEP = 1.0
    GRID_EXTENT = 20

    def __init__(self, parent=None):
        super().__init__(parent)
        self._scene = QGraphicsScene(self)
        self.setScene(self._scene)

        # The one and only Y flip in the whole app (CONTRACTS §1).
        self.setTransform(QTransform(1, 0, 0, -1, 0, 0))

        self.setRenderHint(self.renderHints() | self.renderHints())
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.AnchorUnderMouse)
        self.setBackgroundBrush(QColor(250, 250, 250))

        self._source_paths: list[Path] = []
        self._source_items = []
        self._toolpath_items = []

        self._draw_grid()

    # -- grid / axes ---------------------------------------------------------
    def _draw_grid(self) -> None:
        extent = self.GRID_EXTENT
        step = self.GRID_STEP
        n = int(extent / step)
        for i in range(-n, n + 1):
            x = i * step
            pen = AXIS_PEN if i == 0 else GRID_PEN
            self._scene.addLine(x, -extent, x, extent, pen)
            y = i * step
            pen = AXIS_PEN if i == 0 else GRID_PEN
            self._scene.addLine(-extent, y, extent, y, pen)

    # -- source art -----------------------------------------------------------
    def set_source_paths(self, paths: list[Path]) -> None:
        """Replace the displayed source SVG art with ``paths``."""
        for item in self._source_items:
            self._scene.removeItem(item)
        self._source_items = []

        self._source_paths = list(paths)
        for path in paths:
            qp = _path_to_qpainterpath(path)
            item = self._scene.addPath(qp, SOURCE_PEN)
            self._source_items.append(item)

    def clear_toolpaths(self) -> None:
        for item in self._toolpath_items:
            self._scene.removeItem(item)
        self._toolpath_items = []

    def set_toolpath(self, cut: CutResult | None) -> None:
        """Render a CutResult's toolpath loops (green) / drill points (markers)."""
        self.clear_toolpaths()
        if cut is None:
            return

        if cut.kind == "drill":
            r = max(cut.tooldiameter / 2.0, 0.02)
            for pt in cut.dlist:
                x, y = pt.x + cut.docx, pt.y - cut.docy
                circle = self._scene.addEllipse(x - r, y - r, 2 * r, 2 * r, DRILL_PEN)
                self._toolpath_items.append(circle)
                cross1 = self._scene.addLine(x - r, y, x + r, y, DRILL_PEN)
                cross2 = self._scene.addLine(x, y - r, x, y + r, DRILL_PEN)
                self._toolpath_items.extend([cross1, cross2])
            return

        for loop in cut.rootpath.get_children():
            qp = _loop_to_qpainterpath(loop)
            item = self._scene.addPath(qp, TOOLPATH_PEN)
            self._toolpath_items.append(item)

    # -- zoom / pan -----------------------------------------------------------
    def wheelEvent(self, event) -> None:  # noqa: N802 (Qt override)
        factor = 1.25 if event.angleDelta().y() > 0 else 0.8
        self.scale(factor, factor)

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
