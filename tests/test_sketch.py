import math, random
from makercam.geometry import fit_sketch, CubicBezier, Line, PenBuilder
from makercam.geometry.vec import Vec2

def dist_to_path(path, pt, n=40):
    best = 1e9
    for s in path.segments:
        for ln in s.linearize(0.002):
            ax, ay, bx, by = ln.p1.x, ln.p1.y, ln.p2.x, ln.p2.y
            dx, dy = bx - ax, by - ay
            L = dx * dx + dy * dy or 1e-12
            t = max(0, min(1, ((pt[0] - ax) * dx + (pt[1] - ay) * dy) / L))
            best = min(best, math.hypot(pt[0] - ax - t * dx, pt[1] - ay - t * dy))
    return best

def noisy(pts, amp, seed=1):
    r = random.Random(seed)
    return [(x + r.uniform(-amp, amp), y + r.uniform(-amp, amp)) for x, y in pts]

def test_circle():
    pts = [(10 * math.cos(a), 10 * math.sin(a)) for a in [2 * math.pi * k / 120 for k in range(121)]]
    pts = noisy(pts, 0.03)
    tol = 0.1
    p = fit_sketch(pts, tol)
    assert p.closed
    assert len(p.segments) <= 8
    assert all(isinstance(s, CubicBezier) for s in p.segments)
    assert max(dist_to_path(p, q) for q in pts) < 3 * tol
    b = p.bounds(0.001)
    assert abs((b[2] - b[0]) - 20) < 0.6

def test_square():
    side = []
    n = 25
    for (a, b) in [((0, 0), (10, 0)), ((10, 0), (10, 10)), ((10, 10), (0, 10)), ((0, 10), (0, 0))]:
        for k in range(n):
            side.append((a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n))
    side.append((0, 0))
    pts = noisy(side, 0.02)
    tol = 0.1
    p = fit_sketch(pts, tol)
    assert p.closed
    assert len(p.segments) <= 6
    assert sum(isinstance(s, Line) for s in p.segments) >= 4
    assert max(dist_to_path(p, q) for q in pts) < 3 * tol

def test_open_polyline_with_corner():
    pts = [(i * 0.5, 0) for i in range(21)] + [(10, j * 0.5) for j in range(1, 21)]
    p = fit_sketch(pts, 0.05)
    assert not p.closed and len(p.segments) == 2
    assert all(isinstance(s, Line) for s in p.segments)

def test_degenerate():
    assert fit_sketch([(0, 0)], 0.1) is None
    assert fit_sketch([(0, 0), (0.001, 0)], 0.1) is None
    assert fit_sketch([(0, 0), (5, 0), (10, 0)], 0.1, closed=None) is not None

def test_arc_curve():
    pts = [(10 * math.cos(a), 10 * math.sin(a)) for a in [math.pi * k / 60 for k in range(61)]]
    p = fit_sketch(pts, 0.05)
    assert not p.closed and len(p.segments) <= 3
    assert max(dist_to_path(p, q) for q in pts) < 0.15

# ---- pen builder
def test_pen_lines_and_close():
    pen = PenBuilder(close_radius=0.5)
    pen.click((0, 0)); pen.click((10, 0)); pen.click((10, 10))
    pv = pen.preview_path((0, 5))
    assert len(pv.segments) == 3
    assert pen.press((0.2, 0.1)) is True
    p = pen.finish()
    assert p.closed and len(p.segments) == 3 and all(isinstance(s, Line) for s in p.segments)

def test_pen_cubic():
    pen = PenBuilder(close_radius=0.5)
    pen.press((0, 0)); pen.drag((3, 0)); pen.release()
    pen.press((10, 0)); pen.drag((13, 4)); pen.release((13, 4))
    p = pen.finish(False)
    s = p.segments[0]
    assert isinstance(s, CubicBezier)
    assert (s.c1.x, s.c1.y) == (3, 0)
    assert (s.c2.x, s.c2.y) == (7, -4)
    assert pen.finish() is not None
    pen.undo_last(); assert pen.finish() is None

def test_pen_click_is_corner():
    pen = PenBuilder(close_radius=1)
    pen.press((0, 0)); pen.drag((0.1, 0)); pen.release()
    pen.click((5, 5))
    assert isinstance(pen.finish().segments[0], Line)
