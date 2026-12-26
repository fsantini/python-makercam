"""Freehand sketch fitting (replacement for com/partkart/Sketch.as).

Sketch.as derives corners from curvature/speed heuristics and then fits beziers
recursively (``bezierRecurs``).  That pipeline is tied to mouse timing and the
Flash event loop, so this port uses a robust, self-contained equivalent:

  1. de-duplicate / optionally auto-close the polyline,
  2. detect corners from the turning angle over an arc-length window,
  3. fit each corner-to-corner run with Schneider's least-squares cubic bezier
     fit (error bound = ``tolerance``); runs that are straight within
     ``tolerance`` become :class:`Line` segments.

Input/output are in document units, Y-up; the Path has ``docx = docy = 0``.
"""

from __future__ import annotations

import math

from .vec import Vec2
from .segments import Line, CubicBezier
from .path import Path

CORNER_ANGLE_DEG = 50.0


# -- small vector helpers on (x, y) tuples -----------------------------------
def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1])


def _add(a, b):
    return (a[0] + b[0], a[1] + b[1])


def _mul(a, s):
    return (a[0] * s, a[1] * s)


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1]


def _len(a):
    return math.hypot(a[0], a[1])


def _norm(a):
    n = _len(a)
    return (a[0] / n, a[1] / n) if n > 1e-15 else (0.0, 0.0)


def _dist(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _bez(c, t):
    s = 1 - t
    return (s * s * s * c[0][0] + 3 * s * s * t * c[1][0] + 3 * s * t * t * c[2][0] + t * t * t * c[3][0],
            s * s * s * c[0][1] + 3 * s * s * t * c[1][1] + 3 * s * t * t * c[2][1] + t * t * t * c[3][1])


def _bez1(c, t):
    s = 1 - t
    return tuple(3 * (s * s * (c[1][k] - c[0][k]) + 2 * s * t * (c[2][k] - c[1][k])
                      + t * t * (c[3][k] - c[2][k])) for k in (0, 1))


def _bez2(c, t):
    s = 1 - t
    return tuple(6 * (s * (c[2][k] - 2 * c[1][k] + c[0][k]) + t * (c[3][k] - 2 * c[2][k] + c[1][k]))
                 for k in (0, 1))


# -- Schneider fit -------------------------------------------------------------
def _chord_params(pts):
    u = [0.0]
    for i in range(1, len(pts)):
        u.append(u[-1] + _dist(pts[i], pts[i - 1]))
    total = u[-1] or 1.0
    return [x / total for x in u]


def _generate(pts, u, t1, t2):
    p0, p3 = pts[0], pts[-1]
    a1 = [_mul(t1, 3 * (1 - x) ** 2 * x) for x in u]
    a2 = [_mul(t2, 3 * (1 - x) * x * x) for x in u]
    c00 = c01 = c11 = 0.0
    x0 = x1 = 0.0
    for i, x in enumerate(u):
        c00 += _dot(a1[i], a1[i])
        c01 += _dot(a1[i], a2[i])
        c11 += _dot(a2[i], a2[i])
        b0, b1, b2, b3 = (1 - x) ** 3, 3 * (1 - x) ** 2 * x, 3 * (1 - x) * x * x, x ** 3
        tmp = _sub(pts[i], _add(_mul(p0, b0 + b1), _mul(p3, b2 + b3)))
        x0 += _dot(a1[i], tmp)
        x1 += _dot(a2[i], tmp)
    det = c00 * c11 - c01 * c01
    seg = _dist(p0, p3)
    if abs(det) > 1e-12:
        al = (x0 * c11 - x1 * c01) / det
        ar = (c00 * x1 - c01 * x0) / det
    else:
        al = ar = 0.0
    eps = 1e-6 * seg
    if al < eps or ar < eps:
        al = ar = seg / 3.0
    return [p0, _add(p0, _mul(t1, al)), _add(p3, _mul(t2, ar)), p3]


def _reparam(c, pts, u):
    out = []
    for p, x in zip(pts, u):
        d = _sub(_bez(c, x), p)
        d1, d2 = _bez1(c, x), _bez2(c, x)
        num = _dot(d, d1)
        den = _dot(d1, d1) + _dot(d, d2)
        out.append(x if abs(den) < 1e-14 else min(1.0, max(0.0, x - num / den)))
    return out


def _max_err(c, pts, u):
    worst, idx = 0.0, len(pts) // 2
    for i in range(1, len(pts) - 1):
        d = _dist(_bez(c, u[i]), pts[i])
        if d > worst:
            worst, idx = d, i
    return worst, idx


def _center_tangent(pts, i):
    return _norm(_sub(pts[i - 1], pts[i + 1]))


def _fit(pts, t1, t2, tol, out):
    """Append cubic control tuples fitting ``pts`` to ``out``."""
    n = len(pts)
    if n == 2:
        d = _dist(pts[0], pts[1]) / 3.0
        out.append([pts[0], _add(pts[0], _mul(t1, d)), _add(pts[1], _mul(t2, d)), pts[1]])
        return
    u = _chord_params(pts)
    c = _generate(pts, u, t1, t2)
    err, split = _max_err(c, pts, u)
    if err < tol:
        out.append(c)
        return
    if err < tol * 8:
        for _ in range(6):
            u = _reparam(c, pts, u)
            c = _generate(pts, u, t1, t2)
            err, split = _max_err(c, pts, u)
            if err < tol:
                out.append(c)
                return
    split = min(max(split, 1), n - 2)
    tc = _center_tangent(pts, split)
    _fit(pts[:split + 1], t1, tc, tol, out)
    _fit(pts[split:], _mul(tc, -1), t2, tol, out)


def _end_tangent(pts, at_start, span):
    """Unit tangent pointing *along travel* at the start, *backwards* at the end."""
    if at_start:
        base = pts[0]
        for q in pts[1:]:
            if _dist(q, base) >= span:
                return _norm(_sub(q, base))
        return _norm(_sub(pts[-1], base))
    base = pts[-1]
    for q in reversed(pts[:-1]):
        if _dist(q, base) >= span:
            return _norm(_sub(q, base))
    return _norm(_sub(pts[0], base))


def _is_straight(pts, tol):
    a, b = pts[0], pts[-1]
    ab = _sub(b, a)
    L = _len(ab)
    if L < 1e-12:
        return False
    for p in pts[1:-1]:
        if abs(ab[0] * (p[1] - a[1]) - ab[1] * (p[0] - a[0])) / L > tol:
            return False
    return True


def _fit_run(pts, tol, t1=None, t2=None, span=None):
    """Return list of segments (Line or CubicBezier) for a run of points."""
    if len(pts) < 2:
        return []
    if _is_straight(pts, tol):
        return [Line(Vec2(*pts[0]), Vec2(*pts[-1]))]
    if span is None:
        rl = sum(_dist(pts[i], pts[i + 1]) for i in range(len(pts) - 1))
        span = max(3 * tol, 0.03 * rl)
    if t1 is None:
        t1 = _end_tangent(pts, True, span)
    if t2 is None:
        t2 = _end_tangent(pts, False, span)
    out: list = []
    _fit(pts, t1, t2, tol, out)
    return [CubicBezier(Vec2(*c[0]), Vec2(*c[3]), Vec2(*c[1]), Vec2(*c[2])) for c in out]


# -- corner detection ----------------------------------------------------------
def _cum_len(pts):
    s = [0.0]
    for i in range(1, len(pts)):
        s.append(s[-1] + _dist(pts[i], pts[i - 1]))
    return s


def _find_corners(pts, closed, window):
    """Indices of corner points (interior only unless closed)."""
    n = len(pts)
    s = _cum_len(pts)
    total = s[-1]
    ang = [0.0] * n
    thr = math.radians(CORNER_ANGLE_DEG)

    def at(i, d):
        """Point at arc-length distance d behind (<0) / ahead (>0) of vertex i."""
        target = s[i] + d
        if closed:
            target %= total
        else:
            if target < 0 or target > total:
                return None
        # binary search
        lo, hi = 0, n - 1
        while lo < hi:
            mid = (lo + hi) // 2
            if s[mid] < target:
                lo = mid + 1
            else:
                hi = mid
        j = lo
        if j == 0:
            return pts[0]
        f = (target - s[j - 1]) / ((s[j] - s[j - 1]) or 1.0)
        return (pts[j - 1][0] + (pts[j][0] - pts[j - 1][0]) * f,
                pts[j - 1][1] + (pts[j][1] - pts[j - 1][1]) * f)

    for i in range(n - (1 if closed else 0)):
        a, b = at(i, -window), at(i, window)
        if a is None or b is None:
            continue
        v1, v2 = _sub(pts[i], a), _sub(b, pts[i])
        if _len(v1) < 1e-12 or _len(v2) < 1e-12:
            continue
        cross = v1[0] * v2[1] - v1[1] * v2[0]
        ang[i] = abs(math.atan2(cross, _dot(v1, v2)))
    corners = []
    m = n - (1 if closed else 0)
    for i in range(m):
        if ang[i] < thr:
            continue
        # local maximum within +-window (arc length)
        ok = True
        j = (i - 1) % m if closed else i - 1
        steps = 0
        while 0 <= j < m and steps < m:
            if (s[i] - s[j]) % total > window if closed else abs(s[i] - s[j]) > window:
                break
            if ang[j] > ang[i] or (ang[j] == ang[i] and j < i):
                ok = False
                break
            j = (j - 1) % m if closed else j - 1
            steps += 1
        j = (i + 1) % m if closed else i + 1
        steps = 0
        while ok and 0 <= j < m and steps < m:
            if (s[j] - s[i]) % total > window if closed else abs(s[j] - s[i]) > window:
                break
            if ang[j] > ang[i]:
                ok = False
                break
            j = (j + 1) % m if closed else j + 1
            steps += 1
        if ok:
            corners.append(i)
    return corners


def _dedupe(points, eps):
    out = []
    for p in points:
        q = (float(p[0]), float(p[1]))
        if not out or _dist(q, out[-1]) > eps:
            out.append(q)
    return out


def fit_sketch(points, tolerance: float, closed: bool | None = None):
    """Fit a noisy mouse polyline with lines and cubic beziers.

    ``tolerance`` is the maximum fit error (document units).  ``closed``:
    ``True`` forces closing, ``False`` never closes, ``None`` auto-closes when
    the end lies within ``4 * tolerance`` of the start (and the stroke is long
    enough, > 12 * tolerance).  Returns ``None`` when the stroke is degenerate
    (AS3 also returns null for < 5 points / zero-length).
    """
    tol = max(float(tolerance), 1e-12)
    pts = _dedupe(points, tol * 0.25)
    if len(pts) < 2:
        return None
    total = sum(_dist(pts[i], pts[i + 1]) for i in range(len(pts) - 1))
    if total <= 3 * tol:
        return None
    if closed is None:
        closed = _dist(pts[0], pts[-1]) <= 4 * tol and total > 12 * tol and len(pts) > 3
    if closed:
        if _dist(pts[0], pts[-1]) <= 1e-12:
            pts = pts[:-1]
        if len(pts) < 3:
            return None
        pts.append(pts[0])  # explicit closure
        total = sum(_dist(pts[i], pts[i + 1]) for i in range(len(pts) - 1))
    window = max(3 * tol, total / (28.0 if closed else 20.0))
    window = min(window, total / 6.0)

    corners = _find_corners(pts, closed, window)
    segs: list = []
    n = len(pts)

    if not closed:
        cuts = [0] + [c for c in corners if 0 < c < n - 1] + [n - 1]
        for a, b in zip(cuts, cuts[1:]):
            segs.extend(_fit_run(pts[a:b + 1], tol))
    else:
        m = n - 1  # distinct vertices; pts[m] == pts[0]
        if not corners:
            # Smooth closed curve: split in two halves with shared central tangents.
            span = max(tol, total / 40.0)
            h = m // 2
            ring = pts[:m]

            def tan(i):
                i %= m
                a = ring[(i - 1) % m]
                b = ring[(i + 1) % m]
                # use points ~span away on the ring for stability
                j = 1
                while j < m // 2 and _dist(ring[(i - j) % m], ring[i]) < span:
                    j += 1
                k = 1
                while k < m // 2 and _dist(ring[(i + k) % m], ring[i]) < span:
                    k += 1
                a, b = ring[(i - j) % m], ring[(i + k) % m]
                return _norm(_sub(b, a))

            t0, th = tan(0), tan(h)
            segs.extend(_fit_run(ring[:h + 1], tol, t0, _mul(th, -1)))
            segs.extend(_fit_run(ring[h:] + [ring[0]], tol, th, _mul(t0, -1)))
        else:
            order = sorted(corners)
            # rotate so the first corner is the start
            c0 = order[0]
            ring = pts[:m]
            rot = ring[c0:] + ring[:c0] + [ring[c0]]
            rc = [(c - c0) % m for c in order] + [m]
            rc = sorted(set(rc))
            for a, b in zip(rc, rc[1:]):
                segs.extend(_fit_run(rot[a:b + 1], tol))
    if not segs:
        return None
    # make runs exactly contiguous
    for i in range(len(segs) - 1):
        segs[i + 1].p1 = segs[i].p2.clone() if hasattr(segs[i].p2, "clone") else segs[i].p2
    if closed:
        segs[-1].p2 = segs[0].p1.clone()
    return Path(segments=segs, docx=0.0, docy=0.0, closed=bool(closed))
