"""Node-editing model (port of Path.as dots / pointMove / deleteDot / mergePath ...).

All positions in the API (:class:`Node`, :class:`Handle`, ``new_world_pos``) are
**world** coordinates (Y-up).  Every function returns a *new* path that keeps the
input's ``docx``/``docy``; inputs are never mutated.

Design choices:
  * Anchors are identified by position: segment endpoints within ``NODE_TOL`` share
    one :class:`Node`.  Nodes are numbered in order of first appearance, so after an
    edit that does not change topology the indices are stable.
  * ``move_anchor`` drags bezier control points attached to the endpoint by the same
    delta (as AS3).  A quadratic's single control is left in place.  A
    :class:`CircularArc` touching the anchor is rebuilt as the *minor* arc between
    the new endpoints with the same |radius| and winding (radius is enlarged to half
    the chord if the endpoints get too far apart) — it stays a CircularArc.
"""

from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field

from .vec import Vec2, distance
from .segments import Segment, Line, QuadBezier, CubicBezier, CircularArc
from .path import Path
from .edit import separate

NODE_TOL = 1e-6


# ---------------------------------------------------------------------------
@dataclass
class Node:
    index: int
    pos: Vec2                                   # world
    ends: list = field(default_factory=list)    # [(segment_index, "p1"|"p2"), ...]


@dataclass
class Handle:
    segment: int
    which: str            # "c1" | "c2"
    pos: Vec2             # world
    anchor: Vec2          # world position of the anchor it is attached to
    anchor_node: int = -1


def _w(path: Path, p: Vec2) -> Vec2:
    return path.world(p)


def _local(path: Path, p: Vec2) -> Vec2:
    return Vec2(p.x - path.docx, p.y + path.docy)


def _clone(path: Path) -> Path:
    return copy.deepcopy(path)


def anchors(path: Path, tol: float = NODE_TOL) -> list[Node]:
    nodes: list[Node] = []
    for si, seg in enumerate(path.segments):
        for which in ("p1", "p2"):
            wp = _w(path, getattr(seg, which))
            for n in nodes:
                if distance(n.pos, wp) <= tol:
                    n.ends.append((si, which))
                    break
            else:
                nodes.append(Node(len(nodes), wp, [(si, which)]))
    return nodes


def node_at(path: Path, world_pos, tol: float = NODE_TOL) -> Node | None:
    q = Vec2(world_pos[0], world_pos[1]) if not isinstance(world_pos, Vec2) else world_pos
    best, bd = None, tol
    for n in anchors(path, tol):
        d = distance(n.pos, q)
        if d <= bd:
            best, bd = n, d
    return best


def handles(path: Path, tol: float = NODE_TOL) -> list[Handle]:
    nodes = anchors(path, tol)
    lookup = {}
    for n in nodes:
        for e in n.ends:
            lookup[e] = n.index
    out: list[Handle] = []
    for si, seg in enumerate(path.segments):
        if isinstance(seg, QuadBezier):
            out.append(Handle(si, "c1", _w(path, seg.c1), _w(path, seg.p1), lookup.get((si, "p1"), -1)))
        elif isinstance(seg, CubicBezier):
            out.append(Handle(si, "c1", _w(path, seg.c1), _w(path, seg.p1), lookup.get((si, "p1"), -1)))
            out.append(Handle(si, "c2", _w(path, seg.c2), _w(path, seg.p2), lookup.get((si, "p2"), -1)))
    return out


# -- arc helper ---------------------------------------------------------------
def arc_between(arc: CircularArc, p1: Vec2, p2: Vec2) -> Segment:
    """Minor arc from p1 to p2, keeping |radius| and winding sign of ``arc``."""
    chord = distance(p1, p2)
    if chord < 1e-12:
        return Line(p1, p2)
    r = max(abs(arc.radius), chord / 2.0)
    sign = 1.0 if arc.radius >= 0 else -1.0
    mx, my = (p1.x + p2.x) / 2, (p1.y + p2.y) / 2
    h = math.sqrt(max(0.0, r * r - (chord / 2) ** 2))
    # left normal of p1->p2 for CCW (sign>0), right for CW
    nx, ny = -(p2.y - p1.y) / chord, (p2.x - p1.x) / chord
    c = Vec2(mx + sign * nx * h, my + sign * ny * h)
    return CircularArc(p1, p2, c, sign * r)


def _rebuild(seg: Segment, p1: Vec2, p2: Vec2) -> Segment:
    """Same-type segment with new endpoints (controls copied as-is)."""
    if isinstance(seg, CircularArc):
        return arc_between(seg, p1, p2)
    if isinstance(seg, CubicBezier):
        return CubicBezier(p1, p2, seg.c1, seg.c2)
    if isinstance(seg, QuadBezier):
        return QuadBezier(p1, p2, seg.c1)
    return Line(p1, p2)


# -- moving -------------------------------------------------------------------
def move_anchor(path: Path, node: Node, new_world_pos) -> Path:
    out = _clone(path)
    q = Vec2(new_world_pos[0], new_world_pos[1]) if not isinstance(new_world_pos, Vec2) else new_world_pos
    # always recompute from the *current* position of the node's first end so a
    # stale Node (pos from before an earlier move) still works
    first_si, first_w = node.ends[0]
    cur = _w(out, getattr(out.segments[first_si], first_w))
    dx, dy = q.x - cur.x, q.y - cur.y
    by_seg: dict[int, set] = {}
    for si, which in node.ends:
        by_seg.setdefault(si, set()).add(which)
    for si, wh in by_seg.items():
        seg = out.segments[si]
        p1 = seg.p1.clone()
        p2 = seg.p2.clone()
        if "p1" in wh:
            p1 = Vec2(p1.x + dx, p1.y + dy)
        if "p2" in wh:
            p2 = Vec2(p2.x + dx, p2.y + dy)
        if isinstance(seg, CubicBezier):
            c1 = seg.c1.clone()
            c2 = seg.c2.clone()
            if "p1" in wh:
                c1 = Vec2(c1.x + dx, c1.y + dy)
            if "p2" in wh:
                c2 = Vec2(c2.x + dx, c2.y + dy)
            new = CubicBezier(p1, p2, c1, c2)
        elif isinstance(seg, QuadBezier):
            c = seg.c1.clone()
            if len(wh) == 2:
                c = Vec2(c.x + dx, c.y + dy)
            new = QuadBezier(p1, p2, c)
        elif isinstance(seg, CircularArc):
            new = arc_between(seg, p1, p2)
        else:
            new = Line(p1, p2)
        out.segments[si] = new
    return out


def move_handle(path: Path, handle: Handle, new_world_pos, symmetric: bool = False) -> Path:
    """Move a control point.  ``symmetric=True`` mirrors the opposite handle of the
    neighbouring cubic through the shared anchor (smooth-node editing)."""
    out = _clone(path)
    q = Vec2(new_world_pos[0], new_world_pos[1]) if not isinstance(new_world_pos, Vec2) else new_world_pos
    loc = _local(out, q)
    seg = out.segments[handle.segment]
    setattr(seg, handle.which, loc)
    if symmetric and isinstance(seg, CubicBezier):
        anc = seg.p1 if handle.which == "c1" else seg.p2
        want = "p1" if handle.which == "c1" else "p2"
        for si, other in enumerate(out.segments):
            if other is seg or not isinstance(other, CubicBezier):
                continue
            for ow, oc in (("p1", "c1"), ("p2", "c2")):
                if distance(getattr(other, ow), anc) <= NODE_TOL:
                    setattr(other, oc, Vec2(2 * anc.x - loc.x, 2 * anc.y - loc.y))
    return out


# -- structure ----------------------------------------------------------------
def delete_anchor(path: Path, node: Node) -> list[Path]:
    """Remove an anchor.

    Interior anchor: the two segments meeting there are replaced by one straight
    line between their far endpoints (AS3: neighbours are re-joined).  Open end:
    the adjoining segment is dropped.  A closed outline reduced below 2 segments
    disappears.  Returns the resulting paths (one per continuous run).
    """
    out = _clone(path)
    ends = list(node.ends)
    ins = [si for si, w in ends if w == "p2"]
    outs = [si for si, w in ends if w == "p1"]
    segs = out.segments
    remove: set[int] = set()
    if len(ins) == 1 and len(outs) == 1 and ins[0] != outs[0]:
        a, b = ins[0], outs[0]
        segs[a] = Line(segs[a].p1.clone(), segs[b].p2.clone())
        remove.add(b)
    elif len(ins) == 1 and len(outs) == 1:
        remove.add(ins[0])  # single-segment loop (closed arc): dropping it
    else:
        remove.update(si for si, _ in ends)
    out.segments = [s for i, s in enumerate(segs) if i not in remove]
    if not out.segments:
        return []
    runs = separate(out)
    res = []
    for r in runs:
        if r.closed and len(r.segments) < 2 and not isinstance(r.segments[0], CircularArc):
            continue
        r.closed = bool(r.closed)
        res.append(r)
    if path.closed and len(res) == 1 and not res[0].closed and len(remove) == 1 \
            and len(ins) == 1 and len(outs) == 1:
        res[0].closed = len(res[0].segments) >= 2 and distance(
            res[0].segments[0].p1, res[0].segments[-1].p2) <= NODE_TOL
    return res


def _split(seg: Segment, t: float):
    """Split a segment at parameter t -> (seg_a, seg_b)."""
    def lerp(a, b):
        return Vec2(a.x + (b.x - a.x) * t, a.y + (b.y - a.y) * t)
    if isinstance(seg, CubicBezier):
        a, b, c = lerp(seg.p1, seg.c1), lerp(seg.c1, seg.c2), lerp(seg.c2, seg.p2)
        d, e = lerp(a, b), lerp(b, c)
        m = lerp(d, e)
        return (CubicBezier(seg.p1.clone(), m, a, d), CubicBezier(m.clone(), seg.p2.clone(), e, c))
    if isinstance(seg, QuadBezier):
        a, b = lerp(seg.p1, seg.c1), lerp(seg.c1, seg.p2)
        m = lerp(a, b)
        return (QuadBezier(seg.p1.clone(), m, a), QuadBezier(m.clone(), seg.p2.clone(), b))
    if isinstance(seg, CircularArc):
        c = seg.center
        a1 = math.atan2(seg.p1.y - c.y, seg.p1.x - c.x)
        sweep = math.copysign(seg.length() / (abs(seg.radius) or 1.0), seg.radius)
        am = a1 + sweep * t
        r = abs(seg.radius)
        m = Vec2(c.x + r * math.cos(am), c.y + r * math.sin(am))
        return (CircularArc(seg.p1.clone(), m, c.clone(), seg.radius),
                CircularArc(m.clone(), seg.p2.clone(), c.clone(), seg.radius))
    m = lerp(seg.p1, seg.p2)
    return (Line(seg.p1.clone(), m), Line(m.clone(), seg.p2.clone()))


def insert_anchor(path: Path, segment_index: int, t: float) -> Path:
    """Split segment ``segment_index`` at parameter ``t`` in (0, 1) (shape preserved)."""
    out = _clone(path)
    t = min(1.0, max(0.0, t))
    if t <= 0.0 or t >= 1.0:
        return out
    a, b = _split(out.segments[segment_index], t)
    out.segments[segment_index:segment_index + 1] = [a, b]
    return out


def nearest_on_path(path: Path, world_pos, samples: int = 32):
    """(segment_index, t, world_point, distance) of the closest point, for hit-testing
    before :func:`insert_anchor`.  Sampled + refined; None for empty paths."""
    q = world_pos if isinstance(world_pos, Vec2) else Vec2(world_pos[0], world_pos[1])
    best = None

    def pt(seg, t):
        if hasattr(seg, "point_at"):
            return seg.point_at(t)
        a, _ = _split(seg, t) if 0 < t < 1 else (None, None)
        if t <= 0:
            return seg.p1
        if t >= 1:
            return seg.p2
        return a.p2

    for si, seg in enumerate(path.segments):
        lo, hi = 0.0, 1.0
        for _ in range(3):
            n = samples
            cand = []
            for k in range(n + 1):
                t = lo + (hi - lo) * k / n
                p = _w(path, pt(seg, t))
                cand.append((distance(p, q), t, p))
            cand.sort(key=lambda c: c[0])
            step = (hi - lo) / n
            lo, hi = max(0.0, cand[0][1] - step), min(1.0, cand[0][1] + step)
        d, t, p = cand[0]
        if best is None or d < best[3]:
            best = (si, t, p, d)
    return best


# -- joining / closing -------------------------------------------------------
def _shift(seg: Segment, dx: float, dy: float) -> None:
    def mv(v):
        v.x += dx
        v.y += dy
    mv(seg.p1)
    mv(seg.p2)
    if isinstance(seg, (QuadBezier, CubicBezier)):
        mv(seg.c1)
    if isinstance(seg, CubicBezier):
        mv(seg.c2)
    if isinstance(seg, CircularArc):
        mv(seg.center)


def join_paths(a: Path, b: Path, tol: float) -> Path | None:
    """Join two open chains whose end points lie within ``tol`` (world).  The result
    uses ``a``'s doc offset; the shared junction is snapped to a's point.  Returns
    None if no endpoints coincide (or either path is closed / empty)."""
    if not a.segments or not b.segments or a.closed or b.closed:
        return None
    a_s, a_e = _w(a, a.segments[0].p1), _w(a, a.segments[-1].p2)
    b_s, b_e = _w(b, b.segments[0].p1), _w(b, b.segments[-1].p2)
    cands = [(distance(a_e, b_s), False, False), (distance(a_e, b_e), False, True),
             (distance(a_s, b_e), True, False), (distance(a_s, b_s), True, True)]
    d, a_front, b_rev = min(cands, key=lambda c: c[0])
    if d > tol:
        return None
    from .edit import reverse_path
    A, B = _clone(a), _clone(b)
    if not a_front:
        first, second = A, (reverse_path(B) if b_rev else B)
    else:
        first, second = (reverse_path(B) if b_rev else B), A
    # first ends where second starts; second is moved into first's frame below
    # convert second into first's local frame
    dx = second.docx - first.docx
    dy = -(second.docy - first.docy)
    for s in second.segments:
        _shift(s, dx, dy)
    second.docx, second.docy = first.docx, first.docy
    junction = first.segments[-1].p2
    s0 = second.segments[0]
    s0.p1 = junction.clone()
    if isinstance(s0, CircularArc):
        second.segments[0] = arc_between(s0, s0.p1, s0.p2)
    segs = first.segments + second.segments
    res = Path(segments=segs, docx=first.docx, docy=first.docy, closed=False)
    return res


def close_path(path: Path, tol: float, force: bool = False) -> Path | None:
    """Close an open chain whose ends are within ``tol``: snaps the last endpoint onto
    the first.  With ``force=True`` a closing line is added when the gap is larger.
    Returns None if the ends are further apart than ``tol`` (and not forced)."""
    if not path.segments:
        return None
    out = _clone(path)
    first, last = out.segments[0], out.segments[-1]
    gap = distance(first.p1, last.p2)
    if gap <= max(tol, 0.0):
        if gap > 0:
            if isinstance(last, CircularArc):
                out.segments[-1] = arc_between(last, last.p1, first.p1.clone())
            else:
                last.p2 = first.p1.clone()
        if len(out.segments) == 1 and not isinstance(out.segments[0], CircularArc):
            return None  # a single non-arc segment cannot be closed onto itself
        out.closed = True
        return out
    if force:
        out.segments.append(Line(last.p2.clone(), first.p1.clone()))
        out.closed = True
        return out
    return None


# -- cleanup ------------------------------------------------------------------
def _within(a: Vec2, b: Vec2, tol: float) -> bool:
    return distance(a, b) <= tol


def cleanup(path: Path, tol: float) -> Path:
    """Port of Path.cleanup: flat/degenerate beziers -> lines, drop segments shorter
    than ``tol`` (their neighbours are re-joined at the midpoint)."""
    out = _clone(path)
    segs = out.segments
    if len(segs) < 2:
        return out
    for i, s in enumerate(segs):
        if isinstance(s, CubicBezier):
            if (CubicBezier._is_flat(s, tol) or _within(s.p1, s.c2, tol) or _within(s.p2, s.c1, tol)
                    or (_within(s.p1, s.c1, tol) and _within(s.p2, s.c2, tol))):
                segs[i] = Line(s.p1, s.p2)
            elif _within(s.p1, s.c1, tol):
                segs[i] = QuadBezier(s.p1, s.p2, s.c2)
            elif _within(s.p2, s.c2, tol):
                segs[i] = QuadBezier(s.p1, s.p2, s.c1)
        elif isinstance(s, QuadBezier):
            if QuadBezier._is_flat(s, tol) or _within(s.p1, s.c1, tol) or _within(s.p2, s.c1, tol):
                segs[i] = Line(s.p1, s.p2)
    closed = out.closed
    i = 0
    while i < len(segs):
        s = segs[i]
        if _within(s.p1, s.p2, tol) and len(segs) >= 2:
            prev = segs[i - 1] if i > 0 else (segs[-1] if closed else None)
            nxt = segs[i + 1] if i + 1 < len(segs) else (segs[0] if closed else None)
            if prev is not None and nxt is not None and prev is not nxt:
                mid = Vec2((prev.p2.x + nxt.p1.x) / 2, (prev.p2.y + nxt.p1.y) / 2)
                pi = (i - 1) % len(segs)
                ni = (i + 1) % len(segs)
                segs[pi] = _with_end(segs[pi], "p2", mid)
                segs[ni] = _with_end(segs[ni], "p1", mid)
            del segs[i]
            if len(segs) < 2:
                break
            continue
        i += 1
    return out


def _with_end(seg: Segment, which: str, p: Vec2) -> Segment:
    p1 = p.clone() if which == "p1" else seg.p1
    p2 = p.clone() if which == "p2" else seg.p2
    return _rebuild(seg, p1, p2)
