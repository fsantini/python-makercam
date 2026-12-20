"""Pen tool builder (port of com/partkart/Pen.as).

Click = corner point (line); click-drag = smooth point whose *outgoing* handle
follows the cursor and whose *incoming* handle is its mirror (as in Pen.as,
``c2 = p2 + (p2 - handle)``).  All coordinates are world, Y-up.

Usage by a GUI::

    pen = PenBuilder(close_radius=8/zoom)
    pen.press(p)      # mouse down   (returns True if this press closes the shape)
    pen.drag(p)       # mouse move with button held
    pen.release(p)    # mouse up
    pen.preview_path(cursor)   # while hovering/dragging
    path = pen.finish()        # Enter / double-click
"""

from __future__ import annotations

import math

from .vec import Vec2
from .segments import Line, CubicBezier
from .path import Path


def _v(p) -> Vec2:
    return Vec2(float(p[0]), float(p[1])) if not isinstance(p, Vec2) else p.clone()


class _Anchor:
    def __init__(self, pos: Vec2):
        self.pos = pos
        self.hin: Vec2 | None = None   # incoming handle (before the anchor)
        self.hout: Vec2 | None = None  # outgoing handle (after the anchor)


class PenBuilder:
    def __init__(self, close_radius: float = 0.0, drag_threshold: float | None = None):
        self.close_radius = close_radius
        # a drag shorter than this is treated as a plain click
        self.drag_threshold = close_radius / 4.0 if drag_threshold is None else drag_threshold
        self.anchors: list[_Anchor] = []
        self.closed = False
        self._dragging = False

    # -- state -----------------------------------------------------------
    def __len__(self) -> int:
        return len(self.anchors)

    def is_closing(self, p) -> bool:
        """True if ``p`` is within ``close_radius`` of the first anchor (>= 2 anchors)."""
        if len(self.anchors) < 2 or self.close_radius <= 0:
            return False
        f = self.anchors[0].pos
        q = _v(p)
        return math.hypot(q.x - f.x, q.y - f.y) <= self.close_radius

    # -- input -----------------------------------------------------------
    def press(self, p) -> bool:
        """Mouse down.  Returns True when the press closed the path."""
        if self.closed:
            return True
        if self.is_closing(p):
            self.closed = True
            return True
        self.anchors.append(_Anchor(_v(p)))
        self._dragging = True
        return False

    def drag(self, p) -> None:
        if not self._dragging or not self.anchors:
            return
        a = self.anchors[-1]
        q = _v(p)
        if math.hypot(q.x - a.pos.x, q.y - a.pos.y) < self.drag_threshold:
            a.hin = a.hout = None
            return
        a.hout = q
        a.hin = Vec2(2 * a.pos.x - q.x, 2 * a.pos.y - q.y)

    def release(self, p=None) -> None:
        if p is not None:
            self.drag(p)
        self._dragging = False

    def click(self, p) -> bool:
        closed = self.press(p)
        self.release()
        return closed

    def undo_last(self) -> None:
        if self.closed:
            self.closed = False
        elif self.anchors:
            self.anchors.pop()
        self._dragging = False

    # -- output ----------------------------------------------------------
    @staticmethod
    def _segment(a: _Anchor, b: _Anchor):
        if a.hout is None and b.hin is None:
            return Line(a.pos.clone(), b.pos.clone())
        c1 = a.hout.clone() if a.hout is not None else a.pos.clone()
        c2 = b.hin.clone() if b.hin is not None else b.pos.clone()
        return CubicBezier(a.pos.clone(), b.pos.clone(), c1, c2)

    def _build(self, closed: bool, cursor=None) -> Path | None:
        anchors = list(self.anchors)
        if cursor is not None and anchors and not closed:
            anchors.append(_Anchor(_v(cursor)))
        if len(anchors) < 2:
            return None
        segs = [self._segment(anchors[i], anchors[i + 1]) for i in range(len(anchors) - 1)]
        if closed and len(anchors) >= 2:
            segs.append(self._segment(anchors[-1], anchors[0]))
        segs = [s for s in segs if not (isinstance(s, Line)
                and math.hypot(s.p1.x - s.p2.x, s.p1.y - s.p2.y) < 1e-12)]
        if not segs:
            return None
        return Path(segments=segs, docx=0.0, docy=0.0, closed=closed)

    def preview_path(self, cursor=None) -> Path | None:
        """Path so far plus a rubber-band segment to ``cursor`` (None if < 2 points)."""
        if self._dragging:
            cursor = None  # the in-progress anchor is already the last one
        return self._build(self.closed, cursor)

    def handles(self) -> list[tuple[Vec2, Vec2]]:
        """(anchor, handle) pairs to draw guide lines for the live anchors."""
        out = []
        for a in self.anchors:
            for h in (a.hin, a.hout):
                if h is not None:
                    out.append((a.pos.clone(), h.clone()))
        return out

    def finish(self, closed: bool | None = None) -> Path | None:
        """Final path, or None if fewer than two anchors.  ``closed=None`` keeps
        the auto-close state (set when a press landed on the first point)."""
        if closed is None:
            closed = self.closed
        if closed and len(self.anchors) < 3:
            closed = False
        return self._build(closed)
