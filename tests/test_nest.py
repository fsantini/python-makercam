"""Auto-nesting: GA + raster bottom-left fill, Document adapter."""

import time

import pytest
from shapely.geometry import Polygon
from shapely import affinity

from snakekam.geometry import Path, Line, Vec2
from tests._helpers import cut_params
from snakekam.document import Document
from snakekam import nest as N


def rect(w, h, x=0.0, y=0.0):
    return [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]


def placed_geoms(parts, res):
    out = {}
    for p, pl in zip(parts, res.placements):
        if not pl.placed:
            continue
        g = p.geometry()
        g = affinity.rotate(g, pl.rotation_deg, origin=p.reference)
        out[p.id] = affinity.translate(g, pl.dx, pl.dy)
    return out


def check_valid(parts, res, boundary):
    bpoly = Polygon(boundary)
    geoms = list(placed_geoms(parts, res).items())
    for _, g in geoms:
        assert bpoly.buffer(1e-6).contains(g)
    for i in range(len(geoms)):
        for j in range(i + 1, len(geoms)):
            assert geoms[i][1].intersection(geoms[j][1]).area < 1e-6


def make_parts(n=8, seed=1):
    import random
    r = random.Random(seed)
    return [N.NestPart(i, [rect(r.uniform(1, 3), r.uniform(1, 3), r.uniform(-5, 5), r.uniform(-5, 5))])
            for i in range(n)]


def test_parts_inside_and_disjoint():
    boundary = rect(10, 10, 2, 3)
    parts = make_parts(8)
    res = N.nest_parts(parts, boundary, angles=4, seed=3, generations=4)
    assert not res.unplaced
    assert res.utilization > 0.2
    check_valid(parts, res, boundary)


def test_rotation_needed_for_tall_sheet():
    boundary = rect(2, 10)
    parts = [N.NestPart(0, [rect(8, 0.8)]), N.NestPart(1, [rect(8, 0.8, 20, 20)])]
    res = N.nest_parts(parts, boundary, angles=4, seed=1, generations=2)
    assert not res.unplaced
    assert all(abs(abs(p.rotation_deg) % 180 - 90) < 1e-9 for p in res.placements)
    check_valid(parts, res, boundary)
    # with only one angle the parts cannot fit
    res0 = N.nest_parts(parts, boundary, angles=1, seed=1, generations=1)
    assert len(res0.unplaced) == 2


def test_gap_is_respected():
    boundary = rect(12, 4)
    parts = [N.NestPart(i, [rect(3, 3)]) for i in range(3)]
    res = N.nest_parts(parts, boundary, angles=1, gap=0.5, seed=1, generations=1)
    assert not res.unplaced
    gs = list(placed_geoms(parts, res).values())
    for i in range(3):
        for j in range(i + 1, 3):
            assert gs[i].distance(gs[j]) >= 0.5 - 1e-6


def test_too_many_parts_reports_unplaced():
    boundary = rect(5, 5)
    parts = [N.NestPart(i, [rect(3, 3)]) for i in range(3)]
    res = N.nest_parts(parts, boundary, seed=1, generations=2)
    assert len(res.unplaced) == 2
    check_valid(parts, res, boundary)


def test_hole_in_part_allows_inner_part():
    boundary = rect(10, 10)
    big = N.NestPart(0, [rect(8, 8), rect(5, 5, 1.5, 1.5)])   # square ring
    small = N.NestPart(1, [rect(2, 2)])
    res = N.nest_parts([big, small], boundary, angles=1, seed=1, generations=3, bitmap_size=300)
    assert not res.unplaced
    check_valid([big, small], res, boundary)


def test_progress_cancel_and_seed():
    parts = make_parts(6)
    boundary = rect(10, 10)
    seen = []
    r1 = N.nest_parts(parts, boundary, seed=7, generations=3, progress=seen.append)
    assert seen[-1] == 1.0 and seen == sorted(seen)
    r2 = N.nest_parts(parts, boundary, seed=7, generations=3)
    assert [(p.rotation_deg, p.dx, p.dy, p.placed) for p in r1.placements] == \
           [(p.rotation_deg, p.dx, p.dy, p.placed) for p in r2.placements]

    parts = make_parts(20)
    t0 = time.time()
    calls = {"n": 0}

    def cancel():
        calls["n"] += 1
        return calls["n"] > 5
    r = N.nest_parts(parts, boundary, seed=1, generations=50, cancelled=cancel)
    assert r.cancelled and time.time() - t0 < 3


def _square_path(x, y, s):
    pts = [Vec2(x, y), Vec2(x + s, y), Vec2(x + s, y + s), Vec2(x, y + s)]
    return Path(segments=[Line(pts[i], pts[(i + 1) % 4]) for i in range(4)], closed=True)


def _doc():
    doc = Document("mm")
    bid = doc.add_path(_square_path(0, 0, 60))
    doc.set_nest_boundary(bid)
    ids = [doc.add_path(_square_path(100 + 30 * i, 100, 10 + i)) for i in range(4)]
    for i in ids:
        doc.generate("profile", cut_params(unit="mm", tooldiameter=2.0, outside=True,
                                          targetdepth=-1, stepdown=1, safetyheight=2), [i])
    return doc, bid, ids


def test_nest_document_errors():
    doc = Document("mm")
    with pytest.raises(ValueError, match="material boundary"):
        N.nest_document(doc)
    pid = doc.add_path(Path(segments=[Line(Vec2(0, 0), Vec2(5, 5))], closed=False))
    doc.set_nest_boundary(pid)
    with pytest.raises(ValueError, match="not a closed"):
        N.nest_document(doc)
    doc2 = Document("mm")
    doc2.set_nest_boundary(doc2.add_path(_square_path(0, 0, 10)))
    with pytest.raises(ValueError, match="At least 2"):
        N.nest_document(doc2)


def test_apply_nest_moves_paths_once_and_undo():
    doc, bid, ids = _doc()
    before = {i: doc.bounds([i]) for i in [bid] + ids}
    t0 = time.time()
    res = N.nest_document(doc, angles=4, gap=1.0, seed=2, generations=4)
    assert time.time() - t0 < 20
    assert not res.unplaced
    depth = len(doc._undo)
    moved = N.apply_nest(doc, res.parts, res)
    assert sorted(moved) == sorted(ids)
    assert len(doc._undo) == depth + 1
    assert doc.bounds([bid]) == before[bid]
    bpoly = Polygon(rect(60, 60))
    shapes = []
    for i in ids:
        x0, y0, x1, y1 = doc.bounds([i])
        shapes.append(Polygon(rect(x1 - x0, y1 - y0, x0, y0)))
        assert bpoly.buffer(1e-6).contains(shapes[-1])
    for a in range(4):
        for b in range(a + 1, 4):
            assert shapes[a].distance(shapes[b]) > 0
    assert doc.undo()
    assert {i: doc.bounds([i]) for i in [bid] + ids} == before


def test_grouping_overlapping_toolpaths():
    doc = Document("mm")
    doc.set_nest_boundary(doc.add_path(_square_path(0, 0, 100)))
    a = doc.add_path(_square_path(200, 200, 20))
    b = doc.add_path(_square_path(205, 205, 5))     # inside a -> pocket overlaps profile
    c = doc.add_path(_square_path(300, 300, 10))
    prm = cut_params(unit="mm", tooldiameter=1.0, targetdepth=-1, stepdown=1, safetyheight=2)
    doc.generate("profile", prm, [a])
    doc.generate("pocket", prm, [b])
    doc.generate("profile", prm, [c])
    assert len(N.build_parts(doc, group_overlapping=False)) == 3
    parts = N.build_parts(doc, group_overlapping=True)
    assert len(parts) == 2
    assert sorted(parts[0].path_ids) == sorted([a, b])
