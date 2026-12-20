"""Tab geometry helpers on toolpath loops (port of CutPath tab code).

* :func:`process_tabs` — split a loop's segments at every tab boundary so the
  post-processor can match ``tab.p1`` / ``tab.p2`` to segment endpoints by
  identity (port of ``CutPath.processTabs``).
* :func:`point_at_length` — point + normal angle at an arc length (tab display,
  port of ``getTabPositions``).
* :func:`closest_length` — arc length of the loop point nearest to a point
  (tab dragging, port of ``getClosestPosition`` with an exact projection).
"""

from __future__ import annotations

import dataclasses
import math

from ..geometry.segments import CircularArc, Line, Segment
from ..geometry.vec import Vec2, get_angle
from .loops import Loop

_EPS = 1e-9


def loop_length(loop: Loop) -> float:
    """Total arc length of a loop's segments (CutPath.getLength)."""
    return sum(seg.length() for seg in loop.seglist)


def _arc_sweep(arc: CircularArc) -> float:
    return get_angle(Vec2(arc.p1.x - arc.center.x, arc.p1.y - arc.center.y),
                     Vec2(arc.p2.x - arc.center.x, arc.p2.y - arc.center.y))


def _seg_point(seg: Segment, d: float) -> Vec2:
    """Point at distance ``d`` along ``seg`` from its p1."""
    length = seg.length()
    t = 0.0 if length <= 0 else max(0.0, min(1.0, d / length))
    if isinstance(seg, CircularArc):
        c = seg.center
        a0 = math.atan2(seg.p1.y - c.y, seg.p1.x - c.x)
        r = math.hypot(seg.p1.x - c.x, seg.p1.y - c.y)
        a = a0 + _arc_sweep(seg) * t
        return Vec2(c.x + r * math.cos(a), c.y + r * math.sin(a))
    return Vec2(seg.p1.x + (seg.p2.x - seg.p1.x) * t,
                seg.p1.y + (seg.p2.y - seg.p1.y) * t)


def split_by_length(seg: Segment, d: float, point: Vec2 | None = None) -> tuple[Segment, Segment]:
    """Split ``seg`` at distance ``d``; both halves share the same split Vec2."""
    pt = point if point is not None else _seg_point(seg, d)
    if isinstance(seg, CircularArc):
        return (CircularArc(seg.p1, pt, seg.center.clone(), seg.radius),
                CircularArc(pt, seg.p2, seg.center.clone(), seg.radius))
    return Line(seg.p1, pt), Line(pt, seg.p2)


def process_tabs(loop: Loop) -> Loop:
    """Return a copy of ``loop`` whose segments are split at all tab boundaries.

    Tabs are copied; ``tab.p1`` / ``tab.p2`` of the copies are the identical
    Vec2 objects used as segment endpoints.  A boundary that falls at/after the
    loop end (or before 0) yields ``None`` (as in AS3 where the search runs off
    the end).  The input loop is not modified.
    """
    if not loop.tabs:
        return loop

    tabs = [dataclasses.replace(t, p1=None, p2=None) for t in loop.tabs]
    segs = list(loop.seglist)
    lengths = [s.length() for s in segs]
    total = sum(lengths)

    positions: set[float] = set()
    for t in tabs:
        positions.add(t.location)
        positions.add(t.location + t.tabwidth)
    wanted = sorted(p for p in positions if 0.0 <= p < total - _EPS)

    new_segs: list[Segment] = []
    found: dict[float, Vec2] = {}
    wi = 0
    locus = 0.0
    for seg, seglen in zip(segs, lengths):
        cur = seg
        cur_locus = locus
        while wi < len(wanted) and wanted[wi] < locus + seglen - _EPS:
            pos = wanted[wi]
            wi += 1
            off = pos - cur_locus
            if off <= _EPS:
                found[pos] = cur.p1
                continue
            a, b = split_by_length(cur, off)
            new_segs.append(a)
            found[pos] = a.p2
            cur = b
            cur_locus = pos
        new_segs.append(cur)
        locus += seglen

    for t in tabs:
        t.p1 = found.get(t.location)
        t.p2 = found.get(t.location + t.tabwidth)

    return Loop(seglist=new_segs, pocketdepth=loop.pocketdepth, tabs=tabs,
                children=[], parent=loop.parent)


def point_at_length(loop: Loop, s: float) -> tuple[Vec2, float]:
    """Point at arc length ``s`` and the angle (degrees, Y-up frame) of the
    outward-ish normal there: ``atan2(ny, nx)`` of the segment's left normal
    ``(-dy, dx)`` (AS3 ``getNormal``) for lines, of ``p - center`` for arcs.
    ``s`` is clamped to the loop.
    """
    segs = loop.seglist
    if not segs:
        return Vec2(0.0, 0.0), 0.0
    s = max(0.0, s)
    locus = 0.0
    for i, seg in enumerate(segs):
        length = seg.length()
        if s < locus + length or i == len(segs) - 1:
            d = min(max(s - locus, 0.0), length)
            pt = _seg_point(seg, d)
            if isinstance(seg, CircularArc):
                nx, ny = pt.x - seg.center.x, pt.y - seg.center.y
            else:
                nx, ny = -(seg.p2.y - seg.p1.y), seg.p2.x - seg.p1.x
            return pt, math.degrees(math.atan2(ny, nx))
        locus += length
    raise AssertionError("unreachable")  # pragma: no cover


def closest_length(loop: Loop, point: Vec2) -> float:
    """Arc length along ``loop`` of the point closest to ``point``."""
    best_d2 = math.inf
    best_s = 0.0
    locus = 0.0
    for seg in loop.seglist:
        length = seg.length()
        if isinstance(seg, CircularArc):
            c = seg.center
            sweep = _arc_sweep(seg)
            a0 = math.atan2(seg.p1.y - c.y, seg.p1.x - c.x)
            ap = math.atan2(point.y - c.y, point.x - c.x)
            # angle of point relative to the start, in the sweep direction
            rel = (ap - a0) * (1 if sweep >= 0 else -1)
            rel %= 2 * math.pi
            if rel <= abs(sweep):
                d = rel / abs(sweep) * length if sweep != 0 else 0.0
            else:
                # nearest endpoint
                e1 = math.hypot(point.x - seg.p1.x, point.y - seg.p1.y)
                e2 = math.hypot(point.x - seg.p2.x, point.y - seg.p2.y)
                d = 0.0 if e1 <= e2 else length
        else:
            dx, dy = seg.p2.x - seg.p1.x, seg.p2.y - seg.p1.y
            l2 = dx * dx + dy * dy
            t = 0.0 if l2 == 0 else ((point.x - seg.p1.x) * dx + (point.y - seg.p1.y) * dy) / l2
            t = max(0.0, min(1.0, t))
            d = t * length
        q = _seg_point(seg, d)
        d2 = (q.x - point.x) ** 2 + (q.y - point.y) ** 2
        if d2 < best_d2:
            best_d2, best_s = d2, locus + d
        locus += length
    return best_s
