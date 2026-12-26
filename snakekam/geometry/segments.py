"""Path segment types and faithful linearization.

Ported from the AS3 ``Segment`` hierarchy.  ``linearize(tolerance)`` flattens a
curved segment into a list of :class:`Line` segments using iterative de
Casteljau subdivision with the Roger Willcocks flatness criterion — the same
math and tolerances as ``QuadBezierSegment.as`` / ``CubicBezierSegment.as``.

Only line-flattening (the AS3 ``circle=False`` path) is ported here; that is
what the pyclipper-based CAM needs.  Arc-preserving biarc fitting (the AS3
``circle=True`` path, used to emit nicer G2/G3 moves) is a later milestone —
see CONTRACTS.md.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from .vec import Vec2, get_angle, distance


class Segment:
    """A straight segment from p1 to p2 (base class for all segment types)."""

    def __init__(self, p1: Vec2, p2: Vec2):
        self.p1 = p1
        self.p2 = p2

    def length(self) -> float:
        return distance(self.p1, self.p2)

    def linearize(self, tolerance: float) -> list["Line"]:
        return [Line(self.p1.clone(), self.p2.clone())]

    def reverse(self) -> "Segment":
        return Segment(self.p2.clone(), self.p1.clone())


class Line(Segment):
    """An explicit straight line segment."""

    def reverse(self) -> "Line":
        return Line(self.p2.clone(), self.p1.clone())

    def __repr__(self) -> str:  # pragma: no cover - debug aid
        return f"Line({self.p1.as_tuple()}->{self.p2.as_tuple()})"


class QuadBezier(Segment):
    """Quadratic bezier with control point ``c1`` (port of QuadBezierSegment)."""

    def __init__(self, p1: Vec2, p2: Vec2, c1: Vec2):
        super().__init__(p1, p2)
        self.c1 = c1

    def point_at(self, t: float) -> Vec2:
        f = 1.0 - t
        return Vec2(
            self.p1.x * f * f + self.c1.x * 2 * t * f + self.p2.x * t * t,
            self.p1.y * f * f + self.c1.y * 2 * t * f + self.p2.y * t * t,
        )

    @staticmethod
    def _is_flat(seg: "QuadBezier", tol: float) -> bool:
        # Roger Willcocks flatness criterion (QuadBezierSegment.isflat).
        tolerance = 4 * tol * tol
        ux = 2 * seg.c1.x - seg.p1.x - seg.p2.x
        ux *= ux
        uy = 2 * seg.c1.y - seg.p1.y - seg.p2.y
        uy *= uy
        return (ux + uy) <= tolerance

    def linearize(self, tolerance: float) -> list[Line]:
        # loopdivide: iteratively de Casteljau split at t=0.5 until flat.
        result: list[Line] = []
        stack: list[QuadBezier] = [self]
        while stack:
            seg = stack.pop()
            if self._is_flat(seg, tolerance):
                result.append(Line(seg.p1.clone(), seg.p2.clone()))
                continue
            t = 0.5
            mid1 = Vec2(seg.p1.x + (seg.c1.x - seg.p1.x) * t,
                        seg.p1.y + (seg.c1.y - seg.p1.y) * t)
            mid2 = Vec2(seg.c1.x + (seg.p2.x - seg.c1.x) * t,
                        seg.c1.y + (seg.p2.y - seg.c1.y) * t)
            mid3 = Vec2(mid1.x + (mid2.x - mid1.x) * t,
                        mid1.y + (mid2.y - mid1.y) * t)
            seg1 = QuadBezier(seg.p1, mid3, mid1)
            seg2 = QuadBezier(mid3, seg.p2, mid2)
            # push in reverse so seg1 is processed first (preserve order)
            stack.append(seg2)
            stack.append(seg1)
        return result

    def reverse(self) -> "QuadBezier":
        return QuadBezier(self.p2.clone(), self.p1.clone(), self.c1.clone())


class CubicBezier(Segment):
    """Cubic bezier with control points c1, c2 (port of CubicBezierSegment)."""

    def __init__(self, p1: Vec2, p2: Vec2, c1: Vec2, c2: Vec2):
        super().__init__(p1, p2)
        self.c1 = c1
        self.c2 = c2

    def point_at(self, t: float) -> Vec2:
        f = 1.0 - t
        return Vec2(
            self.p1.x * f * f * f + 3 * self.c1.x * t * f * f
            + 3 * self.c2.x * t * t * f + self.p2.x * t * t * t,
            self.p1.y * f * f * f + 3 * self.c1.y * t * f * f
            + 3 * self.c2.y * t * t * f + self.p2.y * t * t * t,
        )

    @staticmethod
    def _is_flat(seg: "CubicBezier", tol: float) -> bool:
        # Roger Willcocks flatness criterion (CubicBezierSegment.isflat).
        tolerance = 16 * tol * tol
        ux = 3 * seg.c1.x - 2 * seg.p1.x - seg.p2.x
        ux *= ux
        uy = 3 * seg.c1.y - 2 * seg.p1.y - seg.p2.y
        uy *= uy
        vx = 3 * seg.c2.x - 2 * seg.p2.x - seg.p1.x
        vx *= vx
        vy = 3 * seg.c2.y - 2 * seg.p2.y - seg.p1.y
        vy *= vy
        if ux < vx:
            ux = vx
        if uy < vy:
            uy = vy
        return (ux + uy) <= tolerance

    def linearize(self, tolerance: float) -> list[Line]:
        result: list[Line] = []
        stack: list[CubicBezier] = [self]
        while stack:
            seg = stack.pop()
            if self._is_flat(seg, tolerance):
                result.append(Line(seg.p1.clone(), seg.p2.clone()))
                continue
            t = 0.5
            mid1 = Vec2(seg.p1.x + (seg.c1.x - seg.p1.x) * t,
                        seg.p1.y + (seg.c1.y - seg.p1.y) * t)
            mid2 = Vec2(seg.c2.x + (seg.p2.x - seg.c2.x) * t,
                        seg.c2.y + (seg.p2.y - seg.c2.y) * t)
            mid3 = Vec2(seg.c1.x + (seg.c2.x - seg.c1.x) * t,
                        seg.c1.y + (seg.c2.y - seg.c1.y) * t)
            mida = Vec2(mid1.x + (mid3.x - mid1.x) * t,
                        mid1.y + (mid3.y - mid1.y) * t)
            midb = Vec2(mid3.x + (mid2.x - mid3.x) * t,
                        mid3.y + (mid2.y - mid3.y) * t)
            midx = Vec2(mida.x + (midb.x - mida.x) * t,
                        mida.y + (midb.y - mida.y) * t)
            seg1 = CubicBezier(seg.p1, midx, mid1, mida)
            seg2 = CubicBezier(midx, seg.p2, midb, mid2)
            stack.append(seg2)
            stack.append(seg1)
        return result

    def reverse(self) -> "CubicBezier":
        return CubicBezier(self.p2.clone(), self.p1.clone(),
                           self.c2.clone(), self.c1.clone())


class CircularArc(Segment):
    """A circular arc from p1 to p2 about ``center``.

    The **sign of ``radius``** encodes winding direction, matching the AS3
    ``CircularArc``: this is what the G-code post-processor keys on to choose
    G2 (clockwise) vs G3 (counter-clockwise).  Do not drop the sign.
    """

    def __init__(self, p1: Vec2, p2: Vec2, center: Vec2, radius: float):
        super().__init__(p1, p2)
        self.center = center
        self.radius = radius

    def length(self) -> float:
        radians = get_angle(
            Vec2(self.p1.x - self.center.x, self.p1.y - self.center.y),
            Vec2(self.p2.x - self.center.x, self.p2.y - self.center.y),
        )
        return abs(radians * self.radius)

    def linearize(self, tolerance: float) -> list[Line]:
        """Flatten the arc to line segments within ``tolerance`` deviation.

        Segment count derives from the sagitta bound
        ``dtheta = 2*acos(1 - tol/|r|)`` so chord deviation stays under tol.
        """
        r = abs(self.radius)
        if r == 0:
            return [Line(self.p1.clone(), self.p2.clone())]
        sweep = get_angle(
            Vec2(self.p1.x - self.center.x, self.p1.y - self.center.y),
            Vec2(self.p2.x - self.center.x, self.p2.y - self.center.y),
        )
        # guard against tol >= r (degenerate)
        ratio = max(-1.0, min(1.0, 1.0 - min(tolerance, r) / r))
        dtheta = 2 * math.acos(ratio)
        if dtheta <= 0:
            dtheta = abs(sweep)
        segs = max(1, int(math.ceil(abs(sweep) / dtheta)))
        start = math.atan2(self.p1.y - self.center.y, self.p1.x - self.center.x)
        step = sweep / segs
        lines: list[Line] = []
        prev = self.p1.clone()
        for i in range(1, segs + 1):
            if i == segs:
                nxt = self.p2.clone()
            else:
                a = start + step * i
                nxt = Vec2(self.center.x + r * math.cos(a),
                           self.center.y + r * math.sin(a))
            lines.append(Line(prev, nxt))
            prev = nxt
        return lines

    def reverse(self) -> "CircularArc":
        return CircularArc(self.p2.clone(), self.p1.clone(),
                           self.center.clone(), -self.radius)
