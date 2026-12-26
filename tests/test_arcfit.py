import math

from tests._helpers import cut_params, profile, pocket
from snakekam.cam.arcfit import fit_arcs
from snakekam.cam.params import GcodeConfig
from snakekam.geometry.segments import CircularArc, Line
from snakekam.geometry.shapes import circle
from snakekam.geometry.vec import Vec2
from snakekam.postprocess import process
from tests._helpers import square

TOL = 0.001


def _arcs(cut):
    return [s for l in cut.rootpath.get_children() for s in l.seglist
            if isinstance(s, CircularArc)]


def test_square_profile_has_four_corner_arcs():
    for d, code in ((1, "G3"), (2, "G2")):
        cut = profile([square(0, 0, 2)], cut_params(tooldiameter=0.25, outside=True, dir=d,
                                 targetdepth=-0.05, stepdown=0.05), tolerance=TOL)
        fit_arcs(cut, TOL)
        arcs = _arcs(cut)
        assert len(arcs) == 4
        assert all(math.isclose(abs(a.radius), 0.125, rel_tol=1e-3) for a in arcs)
        assert all((a.radius > 0) == (d == 1) for a in arcs)
        gc = process([cut], GcodeConfig("in"))
        assert gc.count(code + " ") == 4
        assert ("G2 " if d == 1 else "G3 ") not in gc
        # no tiny faceting left: 4 lines + 4 arcs
        assert len(cut.rootpath.children[0].seglist) == 8


def test_endpoints_shared_and_within_tolerance():
    cut = profile([square(0, 0, 2)], cut_params(tooldiameter=0.25), tolerance=TOL)
    before = [(s.p1.x, s.p1.y) for s in cut.rootpath.children[0].seglist]
    fit_arcs(cut, TOL)
    segs = cut.rootpath.children[0].seglist
    for a, b in zip(segs, segs[1:] + segs[:1]):
        assert a.p2 is b.p1 or (a.p2.x, a.p2.y) == (b.p1.x, b.p1.y)
    for a in segs:
        if isinstance(a, CircularArc):
            assert math.isclose(math.hypot(a.p1.x - a.center.x, a.p1.y - a.center.y),
                                math.hypot(a.p2.x - a.center.x, a.p2.y - a.center.y),
                                rel_tol=1e-9)
            assert abs(a.length() * 0 + abs(a.radius)
                       - math.hypot(a.p1.x - a.center.x, a.p1.y - a.center.y)) < 1e-9
    # all original vertices are still segment start points
    after = {(s.p1.x, s.p1.y) for s in segs}
    assert after <= set(before)


def test_circle_profile_becomes_few_arcs():
    cut = profile([circle(2.0)], cut_params(tooldiameter=0.25, outside=True), tolerance=TOL)
    n_before = len(cut.rootpath.children[0].seglist)
    fit_arcs(cut, TOL)
    segs = cut.rootpath.children[0].seglist
    assert all(isinstance(s, CircularArc) for s in segs)
    assert 2 <= len(segs) <= 6 < n_before
    for a in segs:
        assert math.isclose(abs(a.radius), 1.125, abs_tol=2 * TOL)
        sweep = abs(math.atan2(0, 1)) + abs(
            math.atan2((a.p1.x - a.center.x) * (a.p2.y - a.center.y)
                       - (a.p1.y - a.center.y) * (a.p2.x - a.center.x),
                       (a.p1.x - a.center.x) * (a.p2.x - a.center.x)
                       + (a.p1.y - a.center.y) * (a.p2.y - a.center.y)))
        assert sweep < math.pi


def test_regular_polygon_corners_are_not_fitted():
    n = 6
    pts = [Vec2(10 * math.cos(2 * math.pi * i / n), 10 * math.sin(2 * math.pi * i / n))
           for i in range(n)]
    from snakekam.cam.loops import Loop, CutResult
    loop = Loop(seglist=[Line(pts[i], pts[(i + 1) % n]) for i in range(n)])
    res = CutResult(kind="profile", rootpath=Loop())
    res.rootpath.add_child(loop)
    fit_arcs(res, TOL)
    assert all(type(s) is Line for s in loop.seglist)


def test_mm_scale_and_pocket_robust():
    cut = profile([square(0, 0, 50)], cut_params(tooldiameter=6.0), tolerance=0.01)
    fit_arcs(cut, 0.01)
    assert len(_arcs(cut)) == 4
    cut = pocket([square(0, 0, 50)], cut_params(tooldiameter=6.0, stepover=0.4), tolerance=0.01)
    fit_arcs(cut, 0.01)
    for a in _arcs(cut):
        assert math.isfinite(a.radius) and abs(a.radius) < 1e4
