"""Point / grid snapping (port of Path.snapPoint and the grid snap in Main.as).

AS3 snapped only to open-path end points inside a 20 px radius; here we offer
endpoints (and optionally segment midpoints / arc centres) plus an optional grid.
``radius`` is in document units (the GUI passes ``pixels / zoom``).
"""

from __future__ import annotations

import math

from .vec import Vec2
from .segments import CircularArc
from .path import Path


def _v(p) -> Vec2:
    return p.clone() if isinstance(p, Vec2) else Vec2(float(p[0]), float(p[1]))


def snap_point(p, *, grid: float | None = None, local_points=(), radius: float):
    """Snap ``p`` (Vec2 or (x, y)).  Returns ``(point: Vec2, kind)`` with kind in
    ``{None, "grid", "point"}``.  Point snapping (nearest of ``local_points`` within
    ``radius``) wins over grid snapping; the grid (spacing ``grid``, origin 0,0) only
    snaps when the nearest grid node is within ``radius``."""
    q = _v(p)
    best, bd = None, radius
    for lp in local_points:
        c = _v(lp)
        d = math.hypot(c.x - q.x, c.y - q.y)
        if d <= bd:
            best, bd = c, d
    if best is not None:
        return best, "point"
    if grid and grid > 0:
        g = Vec2(round(q.x / grid) * grid, round(q.y / grid) * grid)
        if math.hypot(g.x - q.x, g.y - q.y) <= radius:
            return g, "grid"
    return q, None


def collect_snap_points(paths, exclude=None, midpoints: bool = False,
                        centers: bool = False) -> list[Vec2]:
    """World-space snap candidates of ``paths`` (anchor points, de-duplicated).
    ``exclude`` is a Path (or iterable of Paths) skipped by identity."""
    if exclude is None:
        ex = ()
    elif isinstance(exclude, Path):
        ex = (exclude,)
    else:
        ex = tuple(exclude)
    out: list[Vec2] = []
    seen: set = set()

    def add(v: Vec2):
        k = (round(v.x, 9), round(v.y, 9))
        if k not in seen:
            seen.add(k)
            out.append(v)

    for path in paths:
        if any(path is e for e in ex):
            continue
        for seg in path.segments:
            add(path.world(seg.p1))
            add(path.world(seg.p2))
            if midpoints:
                add(path.world(Vec2((seg.p1.x + seg.p2.x) / 2, (seg.p1.y + seg.p2.y) / 2)))
            if centers and isinstance(seg, CircularArc):
                add(path.world(seg.center))
    return out
