import math
import pytest
from makercam.geometry import Path, Line, QuadBezier, CubicBezier, CircularArc, Vec2, shapes
from makercam.geometry import nodes as N

def tri(open_=False):
    segs = [Line(Vec2(0, 0), Vec2(4, 0)), Line(Vec2(4, 0), Vec2(4, 3)), Line(Vec2(4, 3), Vec2(0, 0))]
    if open_: segs = segs[:2]
    return Path(segs, closed=not open_)

def test_anchors_and_handles():
    p = tri()
    ns = N.anchors(p)
    assert len(ns) == 3 and all(len(n.ends) == 2 for n in ns)
    c = Path([CubicBezier(Vec2(0, 0), Vec2(4, 0), Vec2(1, 2), Vec2(3, 2))])
    hs = N.handles(c)
    assert [h.which for h in hs] == ["c1", "c2"]
    assert (hs[1].anchor.x, hs[1].anchor.y) == (4, 0)

def test_move_anchor_line_and_docoffset():
    p = tri(); p.docx = 10; p.docy = 5
    n = N.node_at(p, (14, -5))
    q = N.move_anchor(p, n, (15, -3))
    assert (q.docx, q.docy) == (10, 5)
    assert p.segments[0].p2.x == 4   # input unchanged
    assert (q.segments[0].p2.x, q.segments[0].p2.y) == (5, 2)
    assert (q.segments[1].p1.x, q.segments[1].p1.y) == (5, 2)

def test_move_anchor_cubic_controls_follow():
    c = Path([CubicBezier(Vec2(0, 0), Vec2(4, 0), Vec2(1, 2), Vec2(3, 2))])
    q = N.move_anchor(c, N.anchors(c)[0], (1, 1))
    s = q.segments[0]
    assert (s.p1.x, s.p1.y) == (1, 1) and (s.c1.x, s.c1.y) == (2, 3) and (s.c2.x, s.c2.y) == (3, 2)

def test_move_handle():
    c = Path([CubicBezier(Vec2(0, 0), Vec2(4, 0), Vec2(1, 2), Vec2(3, 2))], docx=1)
    h = N.handles(c)[0]
    q = N.move_handle(c, h, (0, 5))
    assert (q.segments[0].c1.x, q.segments[0].c1.y) == (-1, 5)
    qd = Path([QuadBezier(Vec2(0, 0), Vec2(4, 0), Vec2(2, 2))])
    q2 = N.move_handle(qd, N.handles(qd)[0], (2, 6))
    assert q2.segments[0].c1.y == 6

def test_move_anchor_arc_stays_arc():
    p = shapes.circle(10)
    n = N.node_at(p, (5, 0))
    q = N.move_anchor(p, n, (6, 0.5))
    assert all(isinstance(s, CircularArc) for s in q.segments)
    for s in q.segments:
        assert abs(math.hypot(s.p1.x - s.center.x, s.p1.y - s.center.y) - abs(s.radius)) < 1e-9
        assert abs(math.hypot(s.p2.x - s.center.x, s.p2.y - s.center.y) - abs(s.radius)) < 1e-9
        assert s.radius > 0
    assert q.segments[0].p1.x == 6 and q.segments[3].p2.x == 6

def test_delete_anchor():
    p = tri()
    res = N.delete_anchor(p, N.node_at(p, (4, 0)))
    assert len(res) == 1 and len(res[0].segments) == 2
    assert (res[0].segments[0].p2.x, res[0].segments[0].p2.y) == (4, 3)
    # deleting a vertex from a 2-segment closed outline leaves nothing closed
    sq = shapes.rectangle(2, 2)
    r1 = N.delete_anchor(sq, N.anchors(sq)[0])[0]
    assert len(r1.segments) == 3 and r1.closed
    # open end
    o = tri(True)
    r = N.delete_anchor(o, N.node_at(o, (0, 0)))
    assert len(r) == 1 and len(r[0].segments) == 1
    # middle of open path
    r = N.delete_anchor(o, N.node_at(o, (4, 0)))
    assert len(r) == 1 and len(r[0].segments) == 1 and r[0].segments[0].p2.y == 3

def test_insert_anchor():
    c = Path([CubicBezier(Vec2(0, 0), Vec2(4, 0), Vec2(1, 2), Vec2(3, 2))])
    q = N.insert_anchor(c, 0, 0.5)
    assert len(q.segments) == 2
    m = CubicBezier.point_at(c.segments[0], 0.5)
    assert (q.segments[0].p2.x, q.segments[0].p2.y) == pytest.approx((m.x, m.y))
    a = shapes.circle(2)
    q = N.insert_anchor(a, 0, 0.5)
    mid = q.segments[0].p2
    assert (mid.x, mid.y) == pytest.approx((math.cos(math.pi / 4), math.sin(math.pi / 4)))
    l = N.insert_anchor(tri(), 1, 0.5)
    assert len(l.segments) == 4

def test_nearest_on_path():
    p = tri()
    si, t, pt, d = N.nearest_on_path(p, (2, 0.5))
    assert si == 0 and t == pytest.approx(0.5, abs=1e-3) and d == pytest.approx(0.5, abs=1e-3)

def test_join_and_close():
    a = Path([Line(Vec2(0, 0), Vec2(1, 0))])
    b = Path([Line(Vec2(2, 0), Vec2(1.0005, 0))])   # needs reversal
    j = N.join_paths(a, b, 0.01)
    assert len(j.segments) == 2
    assert (j.segments[1].p1.x, j.segments[1].p2.x) == (1, 2)
    assert N.join_paths(a, Path([Line(Vec2(5, 5), Vec2(6, 6))]), 0.01) is None
    # b first
    c = Path([Line(Vec2(-1, 0), Vec2(0.001, 0))])
    j = N.join_paths(a, c, 0.01)
    assert j.segments[0].p1.x == -1 and j.segments[-1].p2.x == 1
    # different docs
    b2 = Path([Line(Vec2(0, 0), Vec2(1, 0))], docx=1)
    j = N.join_paths(a, b2, 0.01)
    assert j.segments[1].p2.x == 2
    # close
    o = Path([Line(Vec2(0, 0), Vec2(1, 0)), Line(Vec2(1, 0), Vec2(1, 1)), Line(Vec2(1, 1), Vec2(0.001, 0))])
    cl = N.close_path(o, 0.01)
    assert cl.closed and cl.segments[-1].p2.x == 0
    assert N.close_path(Path(o.segments[:2]), 0.01) is None
    assert N.close_path(Path(o.segments[:2]), 0.01, force=True).closed

def test_cleanup():
    segs = [Line(Vec2(0, 0), Vec2(2, 0)), Line(Vec2(2, 0), Vec2(2.0001, 0)), Line(Vec2(2.0001, 0), Vec2(2, 2)),
            CubicBezier(Vec2(2, 2), Vec2(0, 0), Vec2(4/3, 4/3), Vec2(2/3, 2/3))]
    p = Path(segs, closed=True)
    c = N.cleanup(p, 0.001)
    assert len(c.segments) == 3
    assert isinstance(c.segments[2], Line)
    assert len(p.segments) == 4
