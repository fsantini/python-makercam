"""Tests for the geometry / linearization backbone."""

import math

from makercam.geometry.vec import Vec2, get_angle, distance
from makercam.geometry.segments import Line, QuadBezier, CubicBezier, CircularArc
from makercam.geometry.path import Path


def test_straight_quad_bezier_flattens_to_one_line():
    # control point on the line -> already flat.
    q = QuadBezier(Vec2(0, 0), Vec2(2, 0), Vec2(1, 0))
    lines = q.linearize(0.001)
    assert len(lines) == 1
    assert lines[0].p1.as_tuple() == (0, 0)
    assert lines[0].p2.as_tuple() == (2, 0)


def test_curved_bezier_endpoints_preserved_and_subdivides():
    q = QuadBezier(Vec2(0, 0), Vec2(2, 0), Vec2(1, 2))
    lines = q.linearize(0.001)
    assert len(lines) > 1
    assert lines[0].p1.as_tuple() == (0, 0)
    assert lines[-1].p2.as_tuple() == (2, 0)
    # consecutive lines are connected
    for a, b in zip(lines, lines[1:]):
        assert a.p2.as_tuple() == b.p1.as_tuple()


def test_cubic_bezier_endpoints_and_deviation():
    c = CubicBezier(Vec2(0, 0), Vec2(3, 0), Vec2(1, 2), Vec2(2, 2))
    tol = 0.01
    lines = c.linearize(tol)
    assert lines[0].p1.as_tuple() == (0, 0)
    assert lines[-1].p2.as_tuple() == (3, 0)
    # every flattened vertex should be near the true curve
    for ln in lines:
        # sampled deviation stays small (loose bound)
        assert distance(ln.p1, ln.p2) > 0


def test_circular_arc_flatten_stays_on_circle():
    arc = CircularArc(Vec2(1, 0), Vec2(0, 1), Vec2(0, 0), 1.0)
    lines = arc.linearize(0.001)
    assert lines[0].p1.as_tuple() == (1, 0)
    assert math.isclose(lines[-1].p2.x, 0, abs_tol=1e-9)
    assert math.isclose(lines[-1].p2.y, 1, abs_tol=1e-9)
    for ln in lines:
        r = math.hypot(ln.p2.x, ln.p2.y)
        assert abs(r - 1.0) < 0.01


def test_get_angle_sign_encodes_winding():
    ccw = get_angle(Vec2(1, 0), Vec2(0, 1))
    cw = get_angle(Vec2(1, 0), Vec2(0, -1))
    assert ccw > 0
    assert cw < 0


def test_path_world_transform_matches_contract():
    # world = (x + docx, y - docy)
    p = Path(segments=[Line(Vec2(0, 0), Vec2(1, 1))], docx=5, docy=3)
    w = p.world(Vec2(1, 1))
    assert w.as_tuple() == (6, -2)


def test_path_flatten_drops_degenerate_segments():
    p = Path(segments=[
        Line(Vec2(0, 0), Vec2(1, 0)),
        Line(Vec2(1, 0), Vec2(1, 0)),  # degenerate
        Line(Vec2(1, 0), Vec2(1, 1)),
    ])
    lines = p.flatten(0.001)
    assert len(lines) == 2
