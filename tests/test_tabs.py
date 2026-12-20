import math
import re

from makercam.cam import CutParams, profile
from makercam.cam.loops import Loop, Tab
from makercam.cam.params import GcodeConfig
from makercam.cam.tabs import process_tabs, point_at_length, closest_length, loop_length
from makercam.geometry.segments import CircularArc, Line
from makercam.geometry.vec import Vec2
from makercam.postprocess import process
from tests._helpers import square


def _sq_loop():
    pts = [Vec2(0, 0), Vec2(4, 0), Vec2(4, 4), Vec2(0, 4)]
    segs = [Line(pts[i], pts[(i + 1) % 4]) for i in range(4)]
    return Loop(seglist=segs)


def test_process_tabs_identity_and_length():
    loop = _sq_loop()
    loop.tabs = [Tab(location=1.0, tabwidth=1.0, tabheight=0.1, diameter=0.1),
                 Tab(location=4.0, tabwidth=2.0, tabheight=0.1, diameter=0.1)]
    out = process_tabs(loop)
    assert len(loop.seglist) == 4  # input untouched
    assert math.isclose(loop_length(out), 16)
    ends = {id(s.p1) for s in out.seglist}
    for t in out.tabs:
        assert id(t.p1) in ends and id(t.p2) in ends
    assert (out.tabs[0].p1.x, out.tabs[0].p1.y) == (1, 0)
    assert (out.tabs[0].p2.x, out.tabs[0].p2.y) == (2, 0)
    assert (out.tabs[1].p1.x, out.tabs[1].p1.y) == (4, 0)
    assert (out.tabs[1].p2.x, out.tabs[1].p2.y) == (4, 2)
    # consecutive segments share the split Vec2
    for a, b in zip(out.seglist, out.seglist[1:]):
        assert a.p2 is b.p1


def test_split_arc():
    arc = CircularArc(Vec2(1, 0), Vec2(0, 1), Vec2(0, 0), 1.0)
    loop = Loop(seglist=[arc], tabs=[Tab(0.5, 0.5, 0.1, 0.1)])
    out = process_tabs(loop)
    assert len(out.seglist) == 3 and all(isinstance(s, CircularArc) for s in out.seglist)
    assert math.isclose(out.tabs[0].p1.x, math.cos(0.5), abs_tol=1e-9)
    assert math.isclose(loop_length(out), math.pi / 2)


def test_point_at_length_and_closest():
    loop = _sq_loop()
    p, ang = point_at_length(loop, 5.0)
    assert (round(p.x, 9), round(p.y, 9)) == (4, 1)
    assert math.isclose(ang, 180.0) or math.isclose(abs(ang), 180.0)  # left normal of +Y edge
    assert math.isclose(closest_length(loop, Vec2(2, -3)), 2.0)
    assert math.isclose(closest_length(loop, Vec2(5, 3)), 7.0)
    arc_loop = Loop(seglist=[CircularArc(Vec2(1, 0), Vec2(0, 1), Vec2(0, 0), 1.0)])
    assert math.isclose(closest_length(arc_loop, Vec2(2, 2)), math.pi / 4)


def test_profile_gcode_tab_z_moves():
    cut = profile([square(0, 0, 4)], CutParams(
        tooldiameter=0.25, outside=True, targetdepth=-0.3, stepdown=0.1,
        stocksurface=0.0, safetyheight=0.2, plungerate=5, feedrate=20))
    loop = cut.rootpath.get_children()[0]
    # tab sitting on a straight stretch of the offset loop's start edge
    loop.tabs = [Tab(location=0.5, tabwidth=1.0, tabheight=0.15, diameter=0.25)]
    gc = process([cut], GcodeConfig())
    lines = gc.split("\r\n")
    zs = [l for l in lines if l.startswith("G1 Z")]
    # tab top = targetdepth + tabheight = -0.15; passes: -0.1, -0.2, -0.3
    # pass -0.1 is above the tab top (no raise); -0.2 and -0.3 raise to -0.15 and back
    assert zs == ["G1 Z-0.1 F5", "G1 Z-0.2 F5", "G1 Z-0.15 F5", "G1 Z-0.2 F5",
                  "G1 Z-0.3 F5", "G1 Z-0.15 F5", "G1 Z-0.3 F5"]
