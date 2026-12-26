"""Pin the output-loop winding convention.

Milestone 1 emits only G1 moves, so cut *direction* (climb vs conventional,
``dir=1/2``) doesn't change where the tool goes.  But milestone 2 will emit
G2/G3 arcs, and ``PostProcessor._is_clockwise`` reads the loop winding to pick
the arc direction.  pyclipper's orientation convention is defined for Y-DOWN
coordinates while our internal frame is Y-UP, so the sense can invert.  These
tests fix the intended convention now so the arc work has a known-good target:

    dir=1 (CCW) -> positive signed area in the Y-up frame
    dir=2 (CW)  -> negative signed area
"""

from snakekam.geometry import Path, Line, Vec2
from tests._helpers import profile, cut_params


def _signed_area(loop) -> float:
    """Shoelace signed area in the Y-up frame (>0 == counter-clockwise)."""
    pts = [seg.p1 for seg in loop.seglist]
    area = 0.0
    n = len(pts)
    for i in range(n):
        a, b = pts[i], pts[(i + 1) % n]
        area += a.x * b.y - b.x * a.y
    return area / 2.0


def _unit_square() -> Path:
    return Path(segments=[
        Line(Vec2(0, 0), Vec2(1, 0)),
        Line(Vec2(1, 0), Vec2(1, 1)),
        Line(Vec2(1, 1), Vec2(0, 1)),
        Line(Vec2(0, 1), Vec2(0, 0)),
    ])


def test_dir1_is_counter_clockwise():
    cut = profile([_unit_square()], cut_params(tooldiameter=0.25, outside=True, dir=1))
    loop = cut.rootpath.get_children()[0]
    assert _signed_area(loop) > 0


def test_dir2_is_clockwise():
    cut = profile([_unit_square()], cut_params(tooldiameter=0.25, outside=True, dir=2))
    loop = cut.rootpath.get_children()[0]
    assert _signed_area(loop) < 0


def test_dir_reverses_winding():
    ccw = profile([_unit_square()], cut_params(tooldiameter=0.25, outside=True, dir=1))
    cw = profile([_unit_square()], cut_params(tooldiameter=0.25, outside=True, dir=2))
    a1 = _signed_area(ccw.rootpath.get_children()[0])
    a2 = _signed_area(cw.rootpath.get_children()[0])
    assert (a1 > 0) != (a2 > 0)
