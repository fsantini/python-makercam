"""CAM operations: profile, pocket, follow, drill (port of *CutObject.as).

These build :class:`~makercam.cam.loops.CutResult` trees consumed verbatim by
``makercam.postprocess.gcode``.  See CONTRACTS.md §4/§5 for the interface and
the pyclipper offset/winding trap this module has to get right.

Offset/winding convention (verified empirically, see ``test_cam.py``):
  * pyclipper's ``PyclipperOffset`` normalizes input orientation internally —
    for a single simple polygon, a positive ``delta`` **always grows** the
    polygon (offsets outward) and a negative ``delta`` **always shrinks** it
    (offsets inward), *regardless* of the input point winding.
  * The polygons pyclipper returns are always CCW-positive (positive
    shoelace/signed area), again regardless of input winding.
  * Therefore: to get a specific output winding (``dir``: 1=CCW, 2=CW) we
    offset first, then reverse the resulting point list if a CW loop was
    requested.

Coordinates: everything here operates in **world** coordinates (Path.to_points
with ``world=True``) and the resulting ``CutResult`` sets ``docx = docy = 0``
(CONTRACTS §4) since the offset/nesting math already bakes doc position into
the output loop points.

Curves: input paths are flattened via ``Path.to_points`` before offsetting, so
every output segment starts out as a :class:`~makercam.geometry.segments.Line`;
:mod:`makercam.cam.arcfit` re-fits circular arcs afterwards (G2/G3).

Nesting: the closed input rings form an even-odd region (containment depth
parity, AS3 ``nestPaths``): a ring inside another is a hole/island.  Profile and
pocket offset the whole region together.  Every output loop is wound per
``params.dir`` (AS3 ``setDirection``), holes included.
"""

from __future__ import annotations

import math

import pyclipper
from shapely.geometry import Point, Polygon

from ..geometry.path import Path, DEFAULT_TOLERANCE
from ..geometry.segments import Line
from ..geometry.vec import Vec2
from .loops import Loop, CutResult
from .params import CutParams

# Scale factor for pyclipper's integer coordinate space. Must be >= 10**precision
# (CONTRACTS §5); GcodeConfig.precision defaults to 4, so use a healthy margin.
SCALE = 10 ** 6


def _dedupe_ring(points: list[Vec2], tol: float = 1e-9) -> list[Vec2]:
    """Drop a closing duplicate point (pyclipper wants an open ring)."""
    if len(points) >= 2:
        p0, pl = points[0], points[-1]
        if abs(p0.x - pl.x) <= tol and abs(p0.y - pl.y) <= tol:
            points = points[:-1]
    return points


def _shoelace(points: list[Vec2]) -> float:
    n = len(points)
    total = 0.0
    for i in range(n):
        a = points[i]
        b = points[(i + 1) % n]
        total += a.x * b.y - b.x * a.y
    return total


def offset_polygon(points: list[Vec2], delta: float,
                    scale: int = SCALE,
                    join_type: int = pyclipper.JT_ROUND,
                    arc_tolerance: float | None = None) -> list[list[Vec2]]:
    """Offset a closed polygon by ``delta`` using pyclipper.

    ``delta > 0`` grows the polygon (outward offset); ``delta < 0`` shrinks it
    (inward offset) — see the module docstring for the verified sign
    convention. Returns a list of resulting contours (each a list of
    :class:`Vec2`, open ring, always CCW-oriented per pyclipper's convention).

    ``arc_tolerance`` is the max deviation of the round-join facets, in geometry
    units.  It MUST be set relative to ``scale``: pyclipper's ArcTolerance is in
    scaled-integer units, so leaving it at pyclipper's default (0.25 scaled
    units = 0.25/scale real units) faceted a single rounded corner into
    hundreds of micro-segments.  We default it to the linearization tolerance.
    """
    ring = _dedupe_ring(points)
    if len(ring) < 3:
        return []

    if arc_tolerance is None:
        arc_tolerance = DEFAULT_TOLERANCE
    pco = pyclipper.PyclipperOffset()
    # ArcTolerance is in scaled units; clamp to >=1 scaled unit to stay valid.
    pco.ArcTolerance = max(arc_tolerance * scale, 1.0)
    scaled = [(int(round(p.x * scale)), int(round(p.y * scale))) for p in ring]
    pco.AddPath(scaled, join_type, pyclipper.ET_CLOSEDPOLYGON)
    solution = pco.Execute(delta * scale)
    return [[Vec2(x / scale, y / scale) for x, y in contour] for contour in solution]



def _is_closed(path: Path, tol: float) -> bool:
    if path.closed:
        return True
    segs = path.segments
    if len(segs) < 2:
        return False
    a, b = segs[0].p1, segs[-1].p2
    return abs(a.x - b.x) <= tol and abs(a.y - b.y) <= tol


def _ring_loop(points: list[Vec2], want_cw: bool, closed: bool = True) -> Loop:
    """Loop of Lines from a point list, wound CW/CCW as requested (closed)."""
    pts = list(points)
    if closed:
        ccw = _shoelace(pts) > 0
        if ccw == want_cw:
            pts.reverse()
    n = len(pts)
    count = n if closed else n - 1
    seglist = []
    for i in range(count):
        p1 = pts[i]
        p2 = pts[(i + 1) % n]
        seglist.append(Line(p1.clone(), p2.clone()))
    # share endpoints between neighbours (identity matters for tabs / arc fit)
    for i in range(len(seglist) - 1):
        seglist[i].p2 = seglist[i + 1].p1
    if closed and seglist:
        seglist[-1].p2 = seglist[0].p1
    return Loop(seglist=seglist, pocketdepth=0)


def _copy_common(result: CutResult, params: CutParams) -> None:
    result.name = params.name
    result.tooldiameter = params.tooldiameter
    result.safetyheight = params.safetyheight
    result.stocksurface = params.stocksurface
    result.targetdepth = params.targetdepth
    result.stepdown = params.stepdown
    result.feedrate = params.feedrate
    result.plungerate = params.plungerate
    result.docx = 0.0
    result.docy = 0.0
    result.processed = True


# ---------------------------------------------------------------------------
# even-odd region handling
# ---------------------------------------------------------------------------

def _closed_rings(paths: list[Path], tolerance: float) -> list[list[Vec2]]:
    rings = []
    for path in paths:
        if not _is_closed(path, tolerance):
            continue
        ring = _dedupe_ring(path.to_points(tolerance, world=True), tolerance * 1e-3)
        if len(ring) >= 3 and abs(_shoelace(ring)) > 0:
            rings.append(ring)
    return rings


def _poly(ring: list[Vec2]) -> Polygon:
    poly = Polygon([(p.x, p.y) for p in ring])
    return poly if poly.is_valid else poly.buffer(0)


def _region_paths(rings: list[list[Vec2]]) -> list[list[tuple[int, int]]]:
    """Scaled integer paths: even containment depth CCW (shell), odd CW (hole)."""
    polys = [_poly(r) for r in rings]
    # a ring vertex (not a representative point, which may sit in a hole)
    probes = [Point(r[0].x, r[0].y) if not pl.is_empty else None
              for r, pl in zip(rings, polys)]
    out = []
    for i, ring in enumerate(rings):
        if probes[i] is None:
            continue
        depth = sum(1 for j in range(len(rings))
                    if j != i and not polys[j].is_empty and polys[j].contains(probes[i]))
        pts = list(ring)
        ccw = _shoelace(pts) > 0
        if ccw == (depth % 2 == 1):
            pts.reverse()
        out.append([(int(round(p.x * SCALE)), int(round(p.y * SCALE))) for p in pts])
    return out


class _Node:
    """One contour of an offset result, with its polytree children."""

    def __init__(self, points: list[Vec2], is_hole: bool):
        self.points = points
        self.is_hole = is_hole
        self.children: list["_Node"] = []


def _offset_region(paths: list[list[tuple[int, int]]], delta: float,
                   arc_tolerance: float) -> list[_Node]:
    """Offset a scaled even-odd region; returns the top-level contour nodes."""
    if not paths:
        return []
    pco = pyclipper.PyclipperOffset()
    pco.ArcTolerance = max(arc_tolerance * SCALE, 1.0)
    for pth in paths:
        pco.AddPath(pth, pyclipper.JT_ROUND, pyclipper.ET_CLOSEDPOLYGON)
    tree = pco.Execute2(delta * SCALE)

    def conv(node) -> _Node | None:
        contour = node.Contour
        pts = [Vec2(x / SCALE, y / SCALE) for x, y in contour]
        n = _Node(pts, node.IsHole)
        for c in node.Childs:
            cn = conv(c)
            if cn is not None:
                n.children.append(cn)
        return n if len(pts) >= 3 else None

    out = []
    for c in tree.Childs:
        cn = conv(c)
        if cn is not None:
            out.append(cn)
    return out


def _flatten_nodes(nodes: list[_Node]) -> list[_Node]:
    out = []
    for n in nodes:
        out.append(n)
        out.extend(_flatten_nodes(n.children))
    return out


def profile(paths: list[Path], params: CutParams,
            tolerance: float = DEFAULT_TOLERANCE) -> CutResult:
    """Offset the nested closed outlines by the tool radius (ProfileCutObject).

    Outside profile: shells grow, holes shrink; inside profile: the opposite.
    Open paths are ignored.
    """
    result = CutResult(kind="profile", rootpath=Loop())
    _copy_common(result, params)

    r = params.tooldiameter / 2.0 + params.roughingclearance
    delta = r if params.outside else -r
    want_cw = (params.dir == 2)

    rings = _closed_rings(paths, tolerance)
    nodes = _offset_region(_region_paths(rings), delta, tolerance)

    def build(node: _Node, parent: Loop, depth: int) -> None:
        loop = _ring_loop(node.points, want_cw)
        loop.pocketdepth = depth
        parent.add_child(loop)
        for c in node.children:
            build(c, loop, depth + 1)

    for n in nodes:
        build(n, result.rootpath, 0)
    return result


def follow(paths: list[Path], params: CutParams,
           tolerance: float = DEFAULT_TOLERANCE) -> CutResult:
    """No offset — cut directly on the path (port of FollowPathCutObject).

    Open paths are cut as open polylines; closed paths become closed loops and
    honour ``dir`` (the AS3 original keeps the drawn direction; we allow
    choosing it for closed loops).
    """
    result = CutResult(kind="follow", rootpath=Loop())
    _copy_common(result, params)
    want_cw = (params.dir == 2)

    for path in paths:
        pts = path.to_points(tolerance, world=True)
        if _is_closed(path, tolerance):
            ring = _dedupe_ring(pts, tolerance * 1e-3)
            if len(ring) < 3:
                continue
            result.rootpath.add_child(_ring_loop(ring, want_cw))
        else:
            if len(pts) < 2:
                continue
            result.rootpath.add_child(_ring_loop(pts, want_cw, closed=False))
    return result


def pocket(paths: list[Path], params: CutParams,
           tolerance: float = DEFAULT_TOLERANCE) -> CutResult:
    """Concentric-ring clearing of the even-odd region (PocketCutObject).

    Ring 0 is the region offset inward by the tool radius (holes/islands grow);
    each following ring set steps a further ``stepover*tooldiameter`` inward
    until nothing is left.  Tree: a shell ring's children are the next shell
    rings inward (found by containment) plus the island (hole) rings of the same
    step, which share the shell's ``pocketdepth`` so the post-processor never
    makes a linear transition across an island (it plunges instead).
    """
    result = CutResult(kind="pocket", rootpath=Loop())
    _copy_common(result, params)

    r = params.tooldiameter / 2.0 + params.roughingclearance
    step = params.stepover * params.tooldiameter
    if step <= 0:
        step = params.tooldiameter * 0.4
    want_cw = (params.dir == 2)
    min_area = math.pi * step * step

    rings = _closed_rings(paths, tolerance)
    region = _region_paths(rings)
    if not region:
        return result

    prev_shells: list[tuple[Polygon, Loop]] = []
    delta = -r
    depth = 0
    for _ in range(100000):
        nodes = _offset_region(region, delta, tolerance)
        flat = _flatten_nodes(nodes)
        if not flat:
            break
        shells = [n for n in flat if not n.is_hole]
        holes = [n for n in flat if n.is_hole]
        # drop slivers that are smaller than the tool can usefully follow
        if depth > 0:
            shells = [n for n in shells if abs(_shoelace(n.points)) >= min_area]
        if not shells:
            break

        cur_shells: list[tuple[Polygon, Loop]] = []
        for n in shells:
            loop = _ring_loop(n.points, want_cw)
            loop.pocketdepth = depth
            poly = _poly(n.points)
            parent: Loop = result.rootpath
            best = math.inf
            probe = poly.representative_point()
            for ppoly, ploop in prev_shells:
                if ppoly.area < best and ppoly.contains(probe):
                    best, parent = ppoly.area, ploop
            parent.add_child(loop)
            cur_shells.append((poly, loop))

        for n in holes:
            loop = _ring_loop(n.points, want_cw)
            loop.pocketdepth = depth
            hpoly = _poly(n.points)
            probe = hpoly.representative_point()
            owner = None
            best = math.inf
            for spoly, sloop in cur_shells:
                if spoly.area < best and spoly.contains(probe):
                    best, owner = spoly.area, sloop
            if owner is None:
                continue
            owner.add_child(loop)

        prev_shells = cur_shells
        depth += 1
        # Offset the ORIGINAL region by the cumulative distance.  Re-offsetting
        # the previous ring adds round-join points at every vertex each pass,
        # doubling the vertex count per ring (exponential blow-up on curves).
        delta = -(r + depth * step)
    return result


def _region_from_nodes(flat: list[_Node]) -> list[list[tuple[int, int]]]:
    out = []
    for n in flat:
        pts = list(n.points)
        ccw = _shoelace(pts) > 0
        if ccw == n.is_hole:
            pts.reverse()
        out.append([(int(round(p.x * SCALE)), int(round(p.y * SCALE))) for p in pts])
    return out


def drill(paths: list[Path], params: CutParams,
          tolerance: float = DEFAULT_TOLERANCE) -> CutResult:
    """Drill points (port of DrillCutObject).

    ``center`` (or ``spacing == 0``): the bounding-box centre of every path —
    open paths included, as in AS3.  Otherwise a ``spacing`` grid of holes
    (first hole one spacing in from the bounding-box corner) kept where the
    path's outline contains the point (each path on its own, no island logic,
    like AS3).
    """
    result = CutResult(kind="drill", rootpath=Loop())
    _copy_common(result, params)

    dlist: list[Vec2] = []
    for path in paths:
        pts = path.to_points(tolerance, world=True)
        if not pts:
            continue
        xs = [p.x for p in pts]
        ys = [p.y for p in pts]
        minx, maxx, miny, maxy = min(xs), max(xs), min(ys), max(ys)

        if params.center or params.spacing <= 0:
            dlist.append(Vec2(minx + (maxx - minx) / 2, miny + (maxy - miny) / 2))
        else:
            ring = _dedupe_ring(pts, tolerance * 1e-3)
            if len(ring) < 3:
                continue
            poly = _poly(ring)
            spacing = params.spacing
            i = 1
            while minx + i * spacing < maxx:
                j = 1
                while miny + j * spacing < maxy:
                    x = minx + i * spacing
                    y = miny + j * spacing
                    if poly.contains(Point(x, y)):
                        dlist.append(Vec2(x, y))
                    j += 1
                i += 1

    result.dlist = dlist
    return result
