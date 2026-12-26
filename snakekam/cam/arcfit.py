"""Re-fit circular arcs into polyline toolpaths so G-code can use G2/G3.

pyclipper hands back polylines; AS3 offsets contain true ``CircularArc``
segments (round corners).  :func:`fit_arcs` recovers them: in every loop it
replaces runs of >= 3 consecutive :class:`Line` segments that lie on a common
circle (vertices within ``tolerance`` of it, every chord's sagitta within
``tolerance`` — which is what keeps real polygon corners as lines) by
:class:`CircularArc` segments.

* Arc endpoints are the *same* ``Vec2`` objects as the neighbouring segments'.
* Each arc sweeps < 180 deg (longer runs are split into equal pieces).
* Radius sign encodes winding (positive = CCW), CONTRACTS §3.
* Near-collinear runs are left as lines; nothing here can emit NaN/inf radii.
"""

from __future__ import annotations

import math

import numpy as np

from ..geometry.segments import CircularArc, Line
from ..geometry.vec import Vec2

_MAX_SWEEP = math.radians(170.0)
FLAT = "flat"   # sentinel: run is straight within tolerance (not a failure)
_MIN_SEGS = 3


def _kasa(pts: list[Vec2]):
    """Least-squares circle through points -> (cx, cy, r) or None."""
    n = len(pts)
    mx = sum(p.x for p in pts) / n
    my = sum(p.y for p in pts) / n
    xs = np.array([p.x - mx for p in pts])
    ys = np.array([p.y - my for p in pts])
    a = np.column_stack([xs, ys, np.ones(n)])
    b = -(xs * xs + ys * ys)
    try:
        sol, *_ = np.linalg.lstsq(a, b, rcond=None)
    except np.linalg.LinAlgError:
        return None
    d, e, f = sol
    cx, cy = -d / 2.0, -e / 2.0
    rr = cx * cx + cy * cy - f
    if not (rr > 0) or not np.isfinite(rr):
        return None
    return cx + mx, cy + my, math.sqrt(rr)


def _fit(pts: list[Vec2], tol: float):
    """Circle for the vertex run or None -> (center Vec2, signed radius, sweep)."""
    first, last = pts[0], pts[-1]
    chord = math.hypot(last.x - first.x, last.y - first.y)
    # collinear within tolerance -> leave as lines
    if chord > 0:
        dx, dy = (last.x - first.x) / chord, (last.y - first.y) / chord
        dev = max(abs((p.x - first.x) * dy - (p.y - first.y) * dx) for p in pts)
        if dev <= tol * 0.25:
            return FLAT
    k = _kasa(pts)
    if k is None:
        return None
    cx, cy, r = k
    # force the circle through both endpoints exactly: project the centre onto
    # the perpendicular bisector of first/last (keeps |c-p1| == |c-p2|)
    if chord > 0:
        mxp, myp = (first.x + last.x) / 2.0, (first.y + last.y) / 2.0
        ux, uy = -(last.y - first.y) / chord, (last.x - first.x) / chord  # bisector dir
        t = (cx - mxp) * ux + (cy - myp) * uy
        cx, cy = mxp + t * ux, myp + t * uy
        r = math.hypot(first.x - cx, first.y - cy)
    if not (r > 0) or not math.isfinite(r) or r > 1e6 * max(tol, 1e-12) * 1e3:
        return None
    # vertices on the circle
    ang = []
    for p in pts:
        if abs(math.hypot(p.x - cx, p.y - cy) - r) > tol:
            return None
        ang.append(math.atan2(p.y - cy, p.x - cx))
    # monotone winding; chords must not bulge more than tol
    total = 0.0
    sign = 0
    for a0, a1 in zip(ang, ang[1:]):
        d = (a1 - a0 + math.pi) % (2 * math.pi) - math.pi
        if d == 0:
            return None
        s = 1 if d > 0 else -1
        if sign == 0:
            sign = s
        elif s != sign:
            return None
        total += d
        half = abs(d) / 2.0
        if half >= math.pi / 2 or r * (1 - math.cos(half)) > 1.5 * tol:
            return None
    return Vec2(cx, cy), sign * r, total


def _fit_run(seglist, i: int, j: int, tol: float):
    """Try to turn lines ``i..j-1`` into arcs; returns list of arcs or None."""
    verts = [seglist[i].p1] + [seglist[k].p2 for k in range(i, j)]
    whole = _fit(verts, tol)
    if whole is None or whole is FLAT:
        return whole
    m = j - i
    k = max(1, math.ceil(abs(whole[2]) / _MAX_SWEEP))
    while k > 1 and m // k < _MIN_SEGS:
        k -= 1
    if abs(whole[2]) / k >= math.radians(179.0):
        return None
    arcs = []
    for piece in range(k):
        a = i + (m * piece) // k
        b = i + (m * (piece + 1)) // k
        pv = [seglist[a].p1] + [seglist[q].p2 for q in range(a, b)]
        fit = _fit(pv, tol) if k > 1 else whole
        if fit is None or fit is FLAT or abs(fit[2]) >= math.radians(179.0):
            return None
        center, radius, _ = fit
        arcs.append(CircularArc(seglist[a].p1, seglist[b - 1].p2, center, radius))
    return arcs


def _fit_loop(seglist: list, tol: float) -> list:
    n = len(seglist)
    out = []
    i = 0
    while i < n:
        if not (type(seglist[i]) is Line):
            out.append(seglist[i])
            i += 1
            continue
        # contiguous Line run starting at i
        end = i + 1
        while (end < n and type(seglist[end]) is Line
               and abs(seglist[end].p1.x - seglist[end - 1].p2.x) < 1e-9
               and abs(seglist[end].p1.y - seglist[end - 1].p2.y) < 1e-9):
            end += 1
        best = None
        # Runs are monotone (if lines i..j fail, any longer run fails too), so
        # grow the run exponentially, then binary-search the longest success:
        # O(L log L) fits per arc instead of O(L^2).
        lo = i + _MIN_SEGS
        skip_to = None
        if lo <= end:
            arcs = _fit_run(seglist, i, lo, tol)
            if arcs is FLAT:
                # Dense polylines look straight over 3 segments: extend until
                # the run curves (flatness is monotone: binary search it).
                flat_hi = lo
                step = 1
                nonflat = None
                while flat_hi < end:
                    j = min(flat_hi + step, end)
                    r_ = _fit_run(seglist, i, j, tol)
                    if r_ is FLAT:
                        flat_hi = j
                        step *= 2
                    else:
                        nonflat = (j, r_)
                        break
                if nonflat is None:
                    skip_to = end                   # straight all the way
                    arcs = None
                else:
                    good, (bad, r_) = flat_hi, nonflat
                    while bad - good > 1:
                        mid = (good + bad) // 2
                        rm = _fit_run(seglist, i, mid, tol)
                        if rm is FLAT:
                            good = mid
                        else:
                            bad, r_ = mid, rm
                    lo, arcs = bad, r_
                    if arcs is None:
                        # straight stretch followed by a non-circular bend:
                        # keep the straight part as lines, resume near the bend
                        skip_to = max(i + 1, bad - _MIN_SEGS)
            if arcs is not None:
                best = (lo, arcs)
                step = 1
                hi = None
                while True:
                    j = min(best[0] + step, end)
                    if j == best[0]:
                        break
                    arcs = _fit_run(seglist, i, j, tol)
                    if arcs is None:
                        hi = j
                        break
                    best = (j, arcs)
                    if j == end:
                        break
                    step *= 2
                if hi is not None:
                    good = best[0]
                    while hi - good > 1:
                        mid = (good + hi) // 2
                        arcs = _fit_run(seglist, i, mid, tol)
                        if arcs is None:
                            hi = mid
                        else:
                            good, best = mid, (mid, arcs)
        if best is None and skip_to is not None:
            out.extend(seglist[i:skip_to])
            i = skip_to
        elif best is None:
            out.append(seglist[i])
            i += 1
        else:
            out.extend(best[1])
            i = best[0]
    return out


def _is_closed(seglist: list) -> bool:
    a, b = seglist[0].p1, seglist[-1].p2
    return abs(a.x - b.x) < 1e-9 and abs(a.y - b.y) < 1e-9


def _fit_loop_cyclic(seglist: list, tol: float) -> list:
    """Fit a loop.  A closed loop is first rotated to start at its longest
    segment — straight edges are long, arc facets short — so no curved stretch
    straddles the start vertex and gets cut in two.  Deterministic."""
    n = len(seglist)
    if n >= 2 * _MIN_SEGS and _is_closed(seglist) and all(type(s) is Line for s in seglist):
        best_s = max(range(n), key=lambda k: (seglist[k].length(), -k))
        if best_s:
            seglist = seglist[best_s:] + seglist[:best_s]
    return _fit_loop(seglist, tol)


def fit_arcs(result, tolerance: float) -> None:
    """In-place arc fitting of every loop of ``result`` (not for drills)."""
    if result is None or getattr(result, "kind", None) == "drill" or tolerance <= 0:
        return None
    for loop in result.rootpath.get_children():
        if len(loop.seglist) >= _MIN_SEGS:
            loop.seglist = _fit_loop_cyclic(loop.seglist, tolerance)
    return None
