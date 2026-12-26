import math
import re

import pytest

from tests._helpers import cut_params, profile
from snakekam.cam.loops import Loop, Tab
from snakekam.cam.params import GcodeConfig
from snakekam.cam.tabs import process_tabs, point_at_length, closest_length, loop_length
from snakekam.geometry.segments import CircularArc, Line
from snakekam.geometry.vec import Vec2
from snakekam.postprocess import process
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
    cut = profile([square(0, 0, 4)], cut_params(
        tooldiameter=0.25, outside=True, targetdepth=-0.3, stepdown=0.1,
        stocksurface=0.0, safetyheight=0.2, plungerate=5, feedrate=20))
    loop = cut.rootpath.get_children()[0]
    # tab sitting on a straight stretch of the offset loop's start edge
    loop.tabs = [Tab(location=0.5, tabwidth=1.0, tabheight=0.15, diameter=0.25)]
    gc = process([cut], GcodeConfig("in"))
    lines = gc.split("\r\n")
    zs = [l for l in lines if l.startswith("G1 Z")]
    # tab top = targetdepth + tabheight = -0.15; passes: -0.1, -0.2, -0.3
    # pass -0.1 is above the tab top (no raise); -0.2 and -0.3 raise to -0.15 and back
    assert zs == ["G1 Z-0.1 F5", "G1 Z-0.2 F5", "G1 Z-0.15 F5", "G1 Z-0.2 F5",
                  "G1 Z-0.3 F5", "G1 Z-0.15 F5", "G1 Z-0.3 F5"]


# -- Document.add_tabs: the material really left ------------------------------

def _profiled(size, tool=5.0, unit="mm"):
    from snakekam.cam.params import default_params
    from snakekam.document import Document
    from snakekam.geometry import shapes
    from dataclasses import replace
    doc = Document(unit=unit)
    ids = doc.add_paths([shapes.rectangle(size, size)])
    return doc, doc.generate("profile", replace(default_params("profile", unit),
                                                tooldiameter=tool), ids)


def _bridges(doc, tp):
    """Lengths of the cut line the tool leaves standing at full depth."""
    from shapely.geometry import LineString
    from shapely.ops import linemerge, unary_union
    from snakekam.postprocess import parse_moves
    flat = [m for m in parse_moves(doc.to_gcode([tp])).moves
            if m.kind != "rapid" and m.start[2] == m.end[2] and m.start[:2] != m.end[:2]]
    line = unary_union([LineString([m.start[:2], m.end[:2]]) for m in flat])
    deep = unary_union([LineString([m.start[:2], m.end[:2]]) for m in flat
                        if m.end[2] == tp.params.targetdepth])
    left = line.difference(deep.buffer(tp.params.tooldiameter / 2, 64))
    left = linemerge(left) if left.geom_type == "MultiLineString" else left
    return sorted(round(g.length, 2) for g in getattr(left, "geoms", [left]) if g.length > 0.5)


def test_default_tabs_leave_the_requested_material():
    doc, tp = _profiled(100)
    assert doc.add_tabs([tp], 100, 5, 2) == 4
    bridges = _bridges(doc, tp)
    assert len(bridges) == 4 and min(bridges) >= 4.0 and max(bridges) == 5.0


def test_changing_the_tool_keeps_the_material():
    from dataclasses import replace
    doc, tp = _profiled(100)
    doc.add_tabs([tp], 100, 5, 2)
    doc.update_toolpath(tp, params=replace(tp.params, tooldiameter=8.0))
    assert [s.width for s in tp.tabs[0]] == [13] * 4
    doc.batch_update([tp], tooldiameter=3.0)
    assert [s.width for s in tp.tabs[0]] == [8] * 4


def test_small_outlines_get_two_tabs_one_or_none():
    for size, width, expected in ((15, 5, 2), (1.5, 5, 1), (1.5, 20, 0)):
        doc, tp = _profiled(size)
        assert doc.add_tabs([tp], 100, width, 2) == expected, size
        assert len(tp.tabs.get(0, [])) == expected
    doc, tp = _profiled(15)
    doc.add_tabs([tp], 100, 5, 2)
    a, b = tp.tabs[0]
    from snakekam.cam.tabs import loop_length
    assert b.location - a.location == pytest.approx(
        loop_length(tp.result.rootpath.get_children()[0]) / 2)


def test_adding_twice_merges_and_close_spacing_still_cuts():
    doc, tp = _profiled(100)
    doc.add_tabs([tp], 100, 5, 2)
    before = [(s.location, s.width) for s in tp.tabs[0]]
    doc.add_tabs([tp], 100, 5, 2)
    assert [(s.location, s.width) for s in tp.tabs[0]] == before
    doc.clear_tabs([tp])
    doc.add_tabs([tp], 1, 5, 2)
    gaps = [b.location - a.location - a.width for a, b in zip(tp.tabs[0], tp.tabs[0][1:])]
    assert min(gaps) == pytest.approx(5)
