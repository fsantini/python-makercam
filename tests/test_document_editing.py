"""Document editing core: undo/redo, transforms, clipboard, separate, tabs."""

import math

import pytest

from snakekam.geometry import Path, Line, Vec2, CircularArc
from snakekam.geometry.transform import Affine, transform_path
from snakekam.geometry.edit import separate, reverse_path
from tests._helpers import cut_params
from snakekam.document import Document, TabSpec


def _square(x=0.0, y=0.0, s=1.0) -> Path:
    pts = [Vec2(x, y), Vec2(x + s, y), Vec2(x + s, y + s), Vec2(x, y + s)]
    return Path(segments=[Line(pts[i], pts[(i + 1) % 4]) for i in range(4)], closed=True)


def test_affine_compose_and_rotation():
    m = Affine.rotation(90)
    assert m.apply(1, 0) == pytest.approx((0, 1))
    t = Affine.translation(1, 2).then(Affine.scaling(2))
    assert t.apply(0, 0) == pytest.approx((2, 4))
    assert Affine.rotation(30).is_similarity()
    assert not Affine.scaling(2, 1).is_similarity()


def test_transform_path_bakes_doc_offset():
    p = _square()
    p.docx, p.docy = 3.0, 1.0          # world = (x+3, y-1)
    transform_path(p, Affine.translation(1, 1))
    assert (p.docx, p.docy) == (0.0, 0.0)
    assert p.bounds(0.001) == pytest.approx((4, 0, 5, 1))


def test_mirror_flips_arc_winding_and_skew_makes_cubics():
    arc = CircularArc(Vec2(1, 0), Vec2(-1, 0), Vec2(0, 0), 1.0)
    p = Path(segments=[arc])
    transform_path(p, Affine.mirror(horizontal=True))
    assert isinstance(p.segments[0], CircularArc) and p.segments[0].radius == -1.0
    q = Path(segments=[CircularArc(Vec2(1, 0), Vec2(-1, 0), Vec2(0, 0), 1.0)])
    transform_path(q, Affine.skew(0.3, 0))
    assert all(type(s).__name__ == "CubicBezier" for s in q.segments)


def test_undo_redo_roundtrip():
    doc = Document("in")
    doc.add_paths([_square()], label="Add square")
    assert len(doc.path_ids()) == 1
    doc.move_paths(doc.path_ids(), 2, 0)
    assert doc.bounds() == pytest.approx((2, 0, 3, 1))
    assert doc.undo_label() == "Move"
    doc.undo()
    assert doc.bounds() == pytest.approx((0, 0, 1, 1))
    doc.undo()
    assert doc.path_ids() == []
    assert not doc.can_undo()
    doc.redo(); doc.redo()
    assert doc.bounds() == pytest.approx((2, 0, 3, 1))
    assert not doc.can_redo()


def test_undo_restores_toolpaths_and_new_action_clears_redo():
    doc = Document("in")
    ids = doc.add_paths([_square()])
    doc.generate("profile", cut_params(), ids)
    doc.delete_toolpath(doc.toolpaths[0])
    assert doc.toolpaths == []
    doc.undo()
    assert len(doc.toolpaths) == 1 and doc.toolpaths[0].result is not None
    doc.move_paths(ids, 1, 1)
    assert not doc.can_redo()


def test_move_regenerates_toolpath():
    doc = Document("in")
    ids = doc.add_paths([_square()])
    tp = doc.generate("follow", cut_params(), ids)
    before = tp.result.rootpath.get_children()[0].seglist[0].p1.x
    doc.move_paths(ids, 5, 0)
    after = tp.result.rootpath.get_children()[0].seglist[0].p1.x
    assert after - before == pytest.approx(5)


def test_scale_rotate_about_center():
    doc = Document("in")
    doc.add_paths([_square()])
    doc.scale_selected(2, 2)
    assert doc.bounds() == pytest.approx((-0.5, -0.5, 1.5, 1.5))
    doc.rotate_selected(45)
    b = doc.bounds()
    assert (b[2] - b[0]) == pytest.approx(2 * math.sqrt(2))


def test_copy_paste_and_delete():
    doc = Document("in")
    doc.add_paths([_square()])
    assert doc.copy_selected() == 1
    new = doc.paste(at=(10, 10))
    assert doc.selected_ids() == new
    assert doc.bounds(new) == pytest.approx((9.5, 9.5, 10.5, 10.5))
    doc.delete_selected()
    assert len(doc.path_ids()) == 1
    doc.undo()
    assert len(doc.path_ids()) == 2


def test_zero_selected():
    doc = Document("in")
    doc.add_paths([_square(3, 4)])
    doc.zero_selected()
    assert doc.bounds() == pytest.approx((0, 0, 1, 1))
    assert doc.undo_label() == "Move to origin"


def test_separate_and_reverse():
    a, b = _square(), _square(5, 0)
    combined = Path(segments=a.segments + b.segments, closed=True)
    parts = separate(combined)
    assert len(parts) == 2 and all(p.closed for p in parts)
    r = reverse_path(a)
    assert r.segments[0].p1 == a.segments[-1].p2
    doc = Document("in")
    doc.add_paths([combined])
    assert len(doc.separate_selected()) == 2
    assert len(doc.path_ids()) == 2


def test_add_tabs_and_unit_switch_scales_tabs():
    doc = Document("in")
    ids = doc.add_paths([_square(s=4)])
    tp = doc.generate("profile", cut_params(tooldiameter=0.25), ids)
    n = doc.add_tabs([tp], spacing=5, width=0.25, height=0.1)
    assert n >= 3
    loop = tp.result.rootpath.get_children()[0]
    assert len(loop.tabs) == n
    doc.set_unit("mm")
    assert tp.tabs[0][1].location == pytest.approx(5 * 25.4)
    assert len(tp.result.rootpath.get_children()[0].tabs) == n


def test_set_tabs_and_undo():
    doc = Document("in")
    ids = doc.add_paths([_square(s=4)])
    tp = doc.generate("profile", cut_params(), ids)
    doc.set_tabs(tp, 0, [TabSpec(1.0, 0.2, 0.1)])
    assert len(tp.result.rootpath.get_children()[0].tabs) == 1
    doc.undo()
    tp = doc.toolpaths[0]
    assert tp.tabs == {}


def test_to_gcode_subset_and_reorder():
    doc = Document("in")
    ids = doc.add_paths([_square(), _square(3, 0)])
    t1 = doc.generate("follow", cut_params(name="a"), ids[:1])
    t2 = doc.generate("follow", cut_params(name="b"), ids[1:])
    g = doc.to_gcode([t2])
    assert "(b)" in g and "(a)" not in g
    doc.move_toolpath(t2, -1)
    assert doc.toolpaths[0] is t2
