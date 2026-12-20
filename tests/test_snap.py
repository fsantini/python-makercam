from makercam.geometry import snap_point, collect_snap_points, shapes
from makercam.geometry.vec import Vec2

def test_point_beats_grid():
    p, k = snap_point((1.04, 1.0), grid=1.0, local_points=[Vec2(1.1, 1.0)], radius=0.2)
    assert k == "point" and (p.x, p.y) == (1.1, 1.0)

def test_grid_and_none():
    p, k = snap_point((2.03, 3.97), grid=1.0, radius=0.1)
    assert k == "grid" and (p.x, p.y) == (2.0, 4.0)
    p, k = snap_point((2.4, 3.5), grid=1.0, radius=0.1)
    assert k is None and (p.x, p.y) == (2.4, 3.5)
    assert snap_point((0, 0), radius=1)[1] is None

def test_collect():
    r = shapes.rectangle(2, 2)
    c = shapes.circle(2, (10, 0))
    pts = collect_snap_points([r, c], exclude=c)
    assert len(pts) == 4
    r.docx = 5; r.docy = 1
    assert Vec2(5, -1) in collect_snap_points([r])
    assert len(collect_snap_points([c], centers=True)) == 5
    assert len(collect_snap_points([r], midpoints=True)) == 8
