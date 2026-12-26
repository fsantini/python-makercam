import math

from tests._helpers import cut_params, profile, pocket, follow, drill
from snakekam.geometry.path import Path
from snakekam.geometry.segments import Line
from snakekam.geometry.vec import Vec2
from snakekam.postprocess import process
from snakekam.cam.params import GcodeConfig
from tests._helpers import square, shoelace, bounds


def test_outside_profile_shrinks_hole():
    outer = square(0, 0, 4)
    hole = square(1, 1, 2)
    cut = profile([outer, hole], cut_params(tooldiameter=0.5, outside=True, dir=1))
    loops = cut.rootpath.get_children()
    assert len(loops) == 2
    areas = sorted(abs(shoelace(l)) for l in loops)
    # hole 2x2 shrinks to 1.5x1.5; outer 4x4 grows to 4.5x4.5 (rounded corners)
    assert math.isclose(areas[0], 1.5 ** 2, rel_tol=1e-2)
    assert 4.5 ** 2 - 0.1 < areas[1] < 4.5 ** 2
    assert all(shoelace(l) > 0 for l in loops)  # dir=1 => every loop CCW
    # tree: hole loop is a child of the outer loop
    top = cut.rootpath.children
    assert len(top) == 1 and len(top[0].children) == 1
    assert top[0].children[0].pocketdepth == 1


def test_inside_profile_grows_hole_and_respects_cw():
    cut = profile([square(0, 0, 4), square(1, 1, 2)],
                  cut_params(tooldiameter=0.5, outside=False, dir=2))
    loops = cut.rootpath.get_children()
    areas = sorted(abs(shoelace(l)) for l in loops)
    assert math.isclose(areas[1], 3.5 ** 2, rel_tol=1e-6)
    assert 2.5 ** 2 - 0.1 < areas[0] < 2.5 ** 2
    assert all(shoelace(l) < 0 for l in loops)


def test_open_paths_ignored_by_profile_and_pocket():
    op = square(closed=False)
    op.segments.pop()  # truly open
    assert profile([op], cut_params()).rootpath.children == []
    assert pocket([op], cut_params()).rootpath.children == []


def test_pocket_leaves_island_uncut():
    p = cut_params(tooldiameter=0.25, stepover=0.5, targetdepth=-0.1, stepdown=0.1)
    cut = pocket([square(0, 0, 4), square(1.5, 1.5, 1)], p)
    loops = cut.rootpath.get_children()
    assert loops
    # island with radius clearance 0.125 => no loop enters [1.375, 2.625]^2
    for l in loops:
        for s in l.seglist:
            pt = s.p1
            dx = max(1.5 - pt.x, 0, pt.x - 2.5)
            dy = max(1.5 - pt.y, 0, pt.y - 2.5)
            assert math.hypot(dx, dy) >= 0.125 - 1e-3
    # some loop wraps the island (a ring around it at depth 0)
    assert any(l.pocketdepth == 0 and bounds(l)[0] < 0.2 for l in loops)
    # island rings exist (they are the ones hugging the island) and are CCW
    assert all(shoelace(l) > 0 for l in loops)
    gc = process([cut], GcodeConfig("in"))
    assert gc and "G1" in gc


def test_pocket_plain_square_chain():
    cut = pocket([square(0, 0, 2)], cut_params(tooldiameter=0.25, stepover=0.4))
    loops = cut.rootpath.get_children()
    depths = [l.pocketdepth for l in loops]
    assert max(depths) >= 3
    # a strict chain: every non-top loop has exactly one child except deepest
    node = cut.rootpath.children[0]
    d = 0
    while node.children:
        assert len(node.children) == 1 and node.children[0].pocketdepth == d + 1
        assert node.children[0].parent is node
        node = node.children[0]
        d += 1


def test_follow_open_path():
    pts = [Vec2(0, 0), Vec2(1, 0), Vec2(1, 1)]
    path = Path(segments=[Line(pts[0], pts[1]), Line(pts[1], pts[2])], closed=False)
    cut = follow([path], cut_params(targetdepth=-0.1, stepdown=0.1))
    loops = cut.rootpath.get_children()
    assert len(loops) == 1 and len(loops[0].seglist) == 2
    end = loops[0].seglist[-1].p2
    assert (end.x, end.y) == (1, 1)  # not closed back to the start
    gc = process([cut], GcodeConfig("in"))
    assert "G1 X1 Y1" in gc


def test_follow_closed_stays_closed():
    cut = follow([square()], cut_params())
    l = cut.rootpath.children[0]
    assert l.seglist[-1].p2 is l.seglist[0].p1


def test_drill_open_path_center_and_fill():
    line = Path(segments=[Line(Vec2(0, 0), Vec2(2, 2))], closed=False)
    cut = drill([line], cut_params(center=True))
    assert len(cut.dlist) == 1 and (cut.dlist[0].x, cut.dlist[0].y) == (1, 1)
    cut = drill([square(0, 0, 1)], cut_params(center=False, spacing=0.25))
    assert len(cut.dlist) == 9  # 3x3 interior grid
