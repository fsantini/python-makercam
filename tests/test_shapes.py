import math
import pytest
from snakekam.geometry import shapes, CircularArc, CubicBezier, Line

def approx_b(b, exp, tol=1e-2):
    return all(abs(x - y) < tol for x, y in zip(b, exp))

def test_circle():
    p = shapes.circle(10, (1, 2))
    assert p.closed and len(p.segments) == 4
    assert all(isinstance(s, CircularArc) and s.radius == 5 for s in p.segments)
    assert approx_b(p.bounds(0.0005), (-4, -3, 6, 7))
    for a, b in zip(p.segments, p.segments[1:] + p.segments[:1]):
        assert (a.p2.x, a.p2.y) == (b.p1.x, b.p1.y)
    # CCW: sweep positive from first quarter
    from snakekam.geometry import Vec2, get_angle
    s = p.segments[0]
    assert get_angle(s.p1 - s.center, s.p2 - s.center) > 0

def test_ellipse():
    p = shapes.ellipse(10, 4, (0, 0))
    assert all(isinstance(s, CubicBezier) for s in p.segments)
    assert approx_b(p.bounds(0.0005), (-5, -2, 5, 2))

def test_rect():
    p = shapes.rectangle(3, 2, (1, 1))
    assert p.closed and len(p.segments) == 4
    assert approx_b(p.bounds(0.001), (1, 1, 4, 3), 1e-9)

def test_rounded_rect():
    p = shapes.rounded_rectangle(10, 6, 2, (0, 0))
    assert sum(isinstance(s, CircularArc) for s in p.segments) == 4
    assert sum(isinstance(s, Line) for s in p.segments) == 4
    assert approx_b(p.bounds(0.0005), (0, 0, 10, 6))
    assert all(s.radius == 2 for s in p.segments if isinstance(s, CircularArc))
    for a, b in zip(p.segments, p.segments[1:] + p.segments[:1]):
        assert math.hypot(a.p2.x - b.p1.x, a.p2.y - b.p1.y) < 1e-12

def test_rounded_rect_clamps_and_full_round():
    p = shapes.rounded_rectangle(10, 4, 99)
    assert approx_b(p.bounds(0.0005), (0, 0, 10, 4))
    assert len(shapes.rounded_rectangle(4, 4, 0).segments) == 4

def test_polygon():
    p = shapes.polygon(6, 5, (1, 1))
    assert len(p.segments) == 6 and p.closed
    v = p.segments[0].p1
    assert (v.x, v.y) == pytest.approx((1, 6))
    for s in p.segments:
        assert math.hypot(s.p1.x - 1, s.p1.y - 1) == pytest.approx(5)
    assert len(shapes.polygon(1, 5).segments) == 3

def test_star():
    p = shapes.star(5, 10, 50)
    assert len(p.segments) == 10
    radii = sorted({round(math.hypot(s.p1.x, s.p1.y), 6) for s in p.segments})
    assert radii == [5.0, 10.0]
    assert len(shapes.star(7, 10, 500).segments) == 14  # clamp to 99
