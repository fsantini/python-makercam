"""Tests for makercam.io.svg_import (see CONTRACTS.md #1, #2, #6)."""

import math

import pytest

from makercam.io.svg_import import parse_svg
from makercam.geometry.segments import CircularArc, CubicBezier

TOL = 0.001


def test_rect_one_inch():
    svg = '<svg xmlns="http://www.w3.org/2000/svg"><rect x="0" y="0" width="72" height="72"/></svg>'
    paths = parse_svg(svg, resolution=72)
    assert len(paths) == 1
    p = paths[0]
    assert p.closed is True

    minx, miny, maxx, maxy = p.bounds(TOL)
    assert minx == pytest.approx(0.0, abs=TOL)
    assert maxx == pytest.approx(1.0, abs=TOL)
    assert miny == pytest.approx(-1.0, abs=TOL)
    assert maxy == pytest.approx(0.0, abs=TOL)

    width = maxx - minx
    height = maxy - miny
    assert width == pytest.approx(1.0, abs=TOL)
    assert height == pytest.approx(1.0, abs=TOL)


def test_triangle_path_endpoints():
    svg = '<svg xmlns="http://www.w3.org/2000/svg"><path d="M0,0 L72,0 L72,72 Z"/></svg>'
    paths = parse_svg(svg, resolution=72)
    assert len(paths) == 1
    p = paths[0]
    assert p.closed is True

    pts = p.to_points(TOL, world=True)
    # SVG (0,0) -> internal (0,0); (72,0) -> (1,0); (72,72) -> (1,-1)
    expected = [(0.0, 0.0), (1.0, 0.0), (1.0, -1.0)]
    got = [(pt.x, pt.y) for pt in pts[:3]]
    for (ex, ey), (gx, gy) in zip(expected, got):
        assert gx == pytest.approx(ex, abs=TOL)
        assert gy == pytest.approx(ey, abs=TOL)


def test_circle_flattens_to_circle():
    svg = '<svg xmlns="http://www.w3.org/2000/svg"><circle cx="36" cy="36" r="36"/></svg>'
    paths = parse_svg(svg, resolution=72)
    assert len(paths) == 1
    p = paths[0]

    has_arc_or_bezier = any(
        isinstance(seg, (CircularArc, CubicBezier)) for seg in p.segments
    )
    assert has_arc_or_bezier

    pts = p.to_points(TOL, world=True)
    center = (0.5, -0.5)
    radius = 0.5
    for pt in pts:
        r = math.hypot(pt.x - center[0], pt.y - center[1])
        assert r == pytest.approx(radius, abs=1e-2)


def test_ellipse_uses_bezier_and_preserves_shape():
    svg = '<svg xmlns="http://www.w3.org/2000/svg"><ellipse cx="36" cy="18" rx="36" ry="18"/></svg>'
    paths = parse_svg(svg, resolution=72)
    assert len(paths) == 1
    p = paths[0]

    # rx != ry -> elliptical, must NOT collapse to a CircularArc.
    assert all(not isinstance(seg, CircularArc) for seg in p.segments)
    assert any(isinstance(seg, CubicBezier) for seg in p.segments)

    center = (0.5, -0.25)
    a, b = 0.5, 0.25
    pts = p.to_points(TOL, world=True)
    for pt in pts:
        val = ((pt.x - center[0]) ** 2) / (a ** 2) + ((pt.y - center[1]) ** 2) / (b ** 2)
        assert val == pytest.approx(1.0, abs=5e-2)


def test_physical_units_resolve_at_72_ppi():
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="1in" height="1in" '
        'viewBox="0 0 72 72"><rect width="72" height="72"/></svg>'
    )
    paths = parse_svg(svg, resolution=72)
    assert len(paths) == 1
    minx, miny, maxx, maxy = paths[0].bounds(TOL)
    assert (maxx - minx) == pytest.approx(1.0, abs=TOL)
    assert (maxy - miny) == pytest.approx(1.0, abs=TOL)


def test_cubic_bezier_segment():
    svg = '<svg xmlns="http://www.w3.org/2000/svg"><path d="M0,0 C10,0 10,72 72,72"/></svg>'
    paths = parse_svg(svg, resolution=72)
    assert len(paths) == 1
    p = paths[0]
    assert len(p.segments) == 1
    seg = p.segments[0]
    assert isinstance(seg, CubicBezier)

    assert seg.p1.x == pytest.approx(0.0, abs=TOL)
    assert seg.p1.y == pytest.approx(0.0, abs=TOL)
    assert seg.p2.x == pytest.approx(1.0, abs=TOL)
    assert seg.p2.y == pytest.approx(-1.0, abs=TOL)
    assert seg.c1.x == pytest.approx(10 / 72, abs=TOL)
    assert seg.c1.y == pytest.approx(0.0, abs=TOL)
    assert seg.c2.x == pytest.approx(10 / 72, abs=TOL)
    assert seg.c2.y == pytest.approx(-1.0, abs=TOL)
