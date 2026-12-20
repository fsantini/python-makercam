"""Parametric primitive shapes (port of Main.addEllipse/addRect/addPolygon/addStar).

All functions are pure geometry, Y-up, in document units, and return a *closed*
:class:`Path` with ``docx = docy = 0`` and points in world coordinates.

Conventions / deliberate differences from AS3:
  * AS3 built circles/ellipses/rects through ``SVGToPath`` and placed them at
    the viewport centre.  Here the caller passes ``center`` / ``corner``.
  * Circles and rounded corners are exact :class:`CircularArc` segments (CCW,
    positive radius), split into quarter arcs (an arc's sweep is derived from
    ``get_angle`` so it can never be >= 180 degrees).  Ellipses are 4 cubics.
  * ``polygon`` / ``star`` copy the AS3 vertex order exactly: the first vertex is
    at the top ``(cx, cy + r)`` and vertices advance *clockwise*
    (``x = r sin a, y = r cos a``).
  * Rectangles / rounded rectangles / circles / ellipses run counter-clockwise.
"""

from __future__ import annotations

import math

from .vec import Vec2
from .segments import Line, CubicBezier, CircularArc
from .path import Path

_KAPPA = 0.5522847498307936  # 4/3 * (sqrt(2) - 1)


def _pt(c) -> Vec2:
    return Vec2(float(c[0]), float(c[1]))


def _closed(segs) -> Path:
    return Path(segments=list(segs), docx=0.0, docy=0.0, closed=True)


def circle(diameter: float, center=(0.0, 0.0)) -> Path:
    """Circle as four CCW quarter arcs, starting at (cx + r, cy)."""
    r = abs(diameter) / 2.0
    c = _pt(center)
    pts = [Vec2(c.x + r, c.y), Vec2(c.x, c.y + r),
           Vec2(c.x - r, c.y), Vec2(c.x, c.y - r)]
    segs = [CircularArc(pts[i].clone(), pts[(i + 1) % 4].clone(), c.clone(), r)
            for i in range(4)]
    return _closed(segs)


def ellipse(width: float, height: float, center=(0.0, 0.0)) -> Path:
    """Axis-aligned ellipse as four CCW cubic beziers, starting at (cx + rx, cy)."""
    rx, ry = abs(width) / 2.0, abs(height) / 2.0
    c = _pt(center)
    k = _KAPPA
    P = [Vec2(c.x + rx, c.y), Vec2(c.x, c.y + ry),
         Vec2(c.x - rx, c.y), Vec2(c.x, c.y - ry)]
    # control offsets for each quadrant
    segs = []
    for i in range(4):
        a, b = P[i], P[(i + 1) % 4]
        if i == 0:
            c1, c2 = Vec2(a.x, a.y + k * ry), Vec2(b.x + k * rx, b.y)
        elif i == 1:
            c1, c2 = Vec2(a.x - k * rx, a.y), Vec2(b.x, b.y + k * ry)
        elif i == 2:
            c1, c2 = Vec2(a.x, a.y - k * ry), Vec2(b.x - k * rx, b.y)
        else:
            c1, c2 = Vec2(a.x + k * rx, a.y), Vec2(b.x, b.y - k * ry)
        segs.append(CubicBezier(a.clone(), b.clone(), c1, c2))
    return _closed(segs)


def rectangle(width: float, height: float, corner=(0.0, 0.0)) -> Path:
    """Rectangle with lower-left ``corner``; CCW four lines starting lower-left."""
    w, h = abs(width), abs(height)
    x, y = float(corner[0]), float(corner[1])
    pts = [Vec2(x, y), Vec2(x + w, y), Vec2(x + w, y + h), Vec2(x, y + h)]
    return _closed(Line(pts[i].clone(), pts[(i + 1) % 4].clone()) for i in range(4))


def rounded_rectangle(width: float, height: float, radius: float,
                      corner=(0.0, 0.0)) -> Path:
    """Rectangle with circular-arc corners (radius clamped to half the short side)."""
    w, h = abs(width), abs(height)
    r = min(abs(radius), w / 2.0, h / 2.0)
    if r <= 1e-12:
        return rectangle(w, h, corner)
    x, y = float(corner[0]), float(corner[1])
    segs = []

    def line(a, b):
        if math.hypot(a.x - b.x, a.y - b.y) > 1e-12:
            segs.append(Line(a, b))

    def arc(a, b, c):
        segs.append(CircularArc(a, b, c, r))

    line(Vec2(x + r, y), Vec2(x + w - r, y))
    arc(Vec2(x + w - r, y), Vec2(x + w, y + r), Vec2(x + w - r, y + r))
    line(Vec2(x + w, y + r), Vec2(x + w, y + h - r))
    arc(Vec2(x + w, y + h - r), Vec2(x + w - r, y + h), Vec2(x + w - r, y + h - r))
    line(Vec2(x + w - r, y + h), Vec2(x + r, y + h))
    arc(Vec2(x + r, y + h), Vec2(x, y + h - r), Vec2(x + r, y + h - r))
    line(Vec2(x, y + h - r), Vec2(x, y + r))
    arc(Vec2(x, y + r), Vec2(x + r, y), Vec2(x + r, y + r))
    return _closed(segs)


def _ring(vertices) -> Path:
    n = len(vertices)
    return _closed(Line(vertices[i].clone(), vertices[(i + 1) % n].clone())
                   for i in range(n))


def polygon(sides: int, radius: float, center=(0.0, 0.0)) -> Path:
    """Regular polygon inscribed in ``radius``; first vertex at top, clockwise (AS3)."""
    sides = max(3, int(sides))
    c = _pt(center)
    r = abs(radius)
    verts = []
    for k in range(sides):
        a = 2 * math.pi * k / sides
        verts.append(Vec2(c.x + r * math.sin(a), c.y + r * math.cos(a)))
    return _ring(verts)


def star(points: int, radius: float, pointiness_percent: float,
         center=(0.0, 0.0)) -> Path:
    """Star with ``points`` tips on ``radius``; inner radius = r*(100-p)/100.

    ``pointiness_percent`` is clamped to [0, 99] like the AS3 dialog.  First tip
    at the top, clockwise; inner vertices sit halfway between tips.
    """
    n = max(3, int(points))
    c = _pt(center)
    r = abs(radius)
    p = min(99.0, max(0.0, abs(pointiness_percent)))
    ri = r * (100.0 - p) / 100.0
    verts = []
    for k in range(n):
        a = 2 * math.pi * k / n
        verts.append(Vec2(c.x + r * math.sin(a), c.y + r * math.cos(a)))
        b = a + math.pi / n
        verts.append(Vec2(c.x + ri * math.sin(b), c.y + ri * math.cos(b)))
    return _ring(verts)
