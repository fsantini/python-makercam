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
every output segment is a :class:`~makercam.geometry.segments.Line` (arcs
become chords) — G-code from these ops is always G0/G1, never G2/G3. This is
an accepted approximation for this milestone (see CONTRACTS.md and the task
brief); a later milestone may re-fit arcs from the offset polylines.
"""

from __future__ import annotations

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


def _ring_to_loop(points: list[Vec2], want_cw: bool) -> Loop:
    """Build a closed :class:`Loop` of Lines from an (open-ring) point list.

    ``points`` is assumed CCW (pyclipper convention); reversed if ``want_cw``.
    """
    pts = list(points)
    if want_cw:
        pts = list(reversed(pts))
    seglist = []
    n = len(pts)
    for i in range(n):
        p1 = pts[i]
        p2 = pts[(i + 1) % n]
        seglist.append(Line(p1.clone(), p2.clone()))
    return Loop(seglist=seglist, pocketdepth=0)


def _path_ring(path: Path, tolerance: float) -> list[Vec2]:
    return _dedupe_ring(path.to_points(tolerance, world=True))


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


def profile(paths: list[Path], params: CutParams,
            tolerance: float = DEFAULT_TOLERANCE) -> CutResult:
    """Offset each path's outline by the tool radius (port of ProfileCutObject)."""
    result = CutResult(kind="profile", rootpath=Loop())
    _copy_common(result, params)

    r = params.tooldiameter / 2.0 + params.roughingclearance
    delta = r if params.outside else -r
    want_cw = (params.dir == 2)

    for path in paths:
        ring = _path_ring(path, tolerance)
        if len(ring) < 3:
            continue
        for contour in offset_polygon(ring, delta, arc_tolerance=tolerance):
            if len(contour) < 3:
                continue
            loop = _ring_to_loop(contour, want_cw)
            result.rootpath.add_child(loop)

    return result


def follow(paths: list[Path], params: CutParams,
           tolerance: float = DEFAULT_TOLERANCE) -> CutResult:
    """No offset — cut directly on the path outline (port of FollowPathCutObject)."""
    result = CutResult(kind="follow", rootpath=Loop())
    _copy_common(result, params)

    want_cw = (params.dir == 2)

    for path in paths:
        ring = _path_ring(path, tolerance)
        if len(ring) < 3:
            continue
        loop = _ring_to_loop(ring, want_cw)
        result.rootpath.add_child(loop)

    return result


def pocket(paths: list[Path], params: CutParams,
           tolerance: float = DEFAULT_TOLERANCE) -> CutResult:
    """Concentric-ring interior clearing (port of PocketCutObject).

    Nesting: each input path's boundary is cleared with a first ring offset
    inward by the tool radius (pocketdepth=0), then successive rings step
    further inward by ``stepover*tooldiameter`` (pocketdepth 1, 2, ...) until
    the offset produces no more area. Because each ring is produced by
    offsetting its immediate parent ring (not the original boundary), the
    pyclipper result is already exactly the set of contours nested inside
    that parent — so the parent/child structure falls out directly from which
    contour a given offset call was applied to, matching CONTRACTS §4's
    parent/pocketdepth requirements that the post-processor's
    plunge-vs-linear logic depends on.
    """
    result = CutResult(kind="pocket", rootpath=Loop())
    _copy_common(result, params)

    r = params.tooldiameter / 2.0 + params.roughingclearance
    step = params.stepover * params.tooldiameter
    if step <= 0:
        step = params.tooldiameter * 0.4
    want_cw = (params.dir == 2)

    for path in paths:
        ring = _path_ring(path, tolerance)
        if len(ring) < 3:
            continue

        # first ring: boundary offset inward by tool radius
        rings = offset_polygon(ring, -r, arc_tolerance=tolerance)
        depth = 0
        # parent loop for each contour at the current depth, keyed by index
        # into `rings` (list of point-lists); track corresponding Loop objs
        current: list[tuple[list[Vec2], Loop]] = []
        for contour in rings:
            if len(contour) < 3:
                continue
            loop = _ring_to_loop(contour, want_cw)
            loop.pocketdepth = depth
            result.rootpath.add_child(loop)
            current.append((contour, loop))

        while current:
            depth += 1
            nxt: list[tuple[list[Vec2], Loop]] = []
            for contour, parent_loop in current:
                offsets = offset_polygon(contour, -step, arc_tolerance=tolerance)
                for ocontour in offsets:
                    if len(ocontour) < 3:
                        continue
                    loop = _ring_to_loop(ocontour, want_cw)
                    loop.pocketdepth = depth
                    parent_loop.add_child(loop)
                    nxt.append((ocontour, loop))
            current = nxt

    return result


def drill(paths: list[Path], params: CutParams,
          tolerance: float = DEFAULT_TOLERANCE) -> CutResult:
    """One drill point per path (port of DrillCutObject, ``center`` case)."""
    result = CutResult(kind="drill", rootpath=Loop())
    _copy_common(result, params)

    dlist: list[Vec2] = []
    for path in paths:
        ring = _path_ring(path, tolerance)
        if len(ring) < 3:
            continue
        poly = Polygon([(p.x, p.y) for p in ring])
        minx, miny, maxx, maxy = poly.bounds

        # AS3 DrillCutObject: bounding-box center whenever center or spacing==0;
        # otherwise a spacing grid of holes clipped to the polygon.  Note this
        # is the *bbox* center, deliberately NOT the area centroid.
        if params.center or params.spacing <= 0:
            dlist.append(Vec2(minx + (maxx - minx) / 2, miny + (maxy - miny) / 2))
        else:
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
