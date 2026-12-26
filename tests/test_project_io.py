"""Project save/load round trips and original-format compatibility."""

from __future__ import annotations

import math
import xml.etree.ElementTree as ET

import pytest

from tests._helpers import cut_params
from snakekam.document import Document, TabSpec
from snakekam.geometry.path import Path
from snakekam.geometry.segments import CircularArc, CubicBezier, Line, QuadBezier
from snakekam.geometry.vec import Vec2
from snakekam.io import (load_project, project_from_svg, project_to_svg,
                         save_project)
from snakekam.cli import main


def _rect(x, y, w, h):
    pts = [Vec2(x, y), Vec2(x + w, y), Vec2(x + w, y + h), Vec2(x, y + h)]
    return Path([Line(pts[i], pts[(i + 1) % 4]) for i in range(4)], closed=True)


def _circle(cx, cy, r):
    c = Vec2(cx, cy)
    q = [Vec2(cx + r, cy), Vec2(cx, cy + r), Vec2(cx - r, cy), Vec2(cx, cy - r)]
    return Path([CircularArc(q[i], q[(i + 1) % 4], c, r) for i in range(4)],
                closed=True)


def _curvy():
    p0, p1, p2, p3 = Vec2(0, 0), Vec2(1, 0), Vec2(1.5, 0.8), Vec2(0.5, 1.2)
    return Path([
        Line(p0, p1),
        QuadBezier(p1, p2, Vec2(1.4, 0.2)),
        CubicBezier(p2, p3, Vec2(1.3, 1.2), Vec2(0.8, 1.5)),
        Line(p3, p0),
    ], docx=0.25, docy=-0.5, closed=True)


def _build(unit):
    s = 1.0 if unit == "in" else 25.4
    doc = Document(unit=unit)
    doc.prefs.arc_fitting = True
    doc.prefs.snap_to_grid = True
    doc.prefs.nest_bitmap_size = 150
    ids = [doc.add_path(_rect(0, 0, 3 * s, 2 * s)),
           doc.add_path(_circle(5 * s, 1 * s, 0.7 * s)),
           doc.add_path(_curvy()),
           doc.add_path(_rect(0.5 * s, 0.5 * s, 1 * s, 0.5 * s))]
    td = 0.125 * s if unit == "in" else 3.0
    base = dict(unit=unit, safetyheight=0.3 * s, stocksurface=0.01 * s, targetdepth=-0.12 * s,
                stepdown=0.04 * s, feedrate=41.0, plungerate=12.5, tooldiameter=td)
    doc.generate("profile", cut_params(name="my prof", outside=False, dir=2,
                                      roughingclearance=0.01 * s, **base), [ids[0]])
    doc.generate("pocket", cut_params(name="pock", stepover=0.55, **base), [ids[1]])
    doc.generate("follow", cut_params(name="fol", **base), [ids[2]])
    doc.generate("drill", cut_params(name="dr", center=False, spacing=0.4 * s, **base),
                 [ids[3]])
    prof = doc.toolpaths[0]
    doc.set_tabs(prof, 0, [TabSpec(0.5 * s, 0.2 * s, 0.05 * s),
                           TabSpec(2.0 * s, 0.2 * s, 0.05 * s)])
    doc.set_visible(doc.toolpaths[2], False)
    doc.set_nest_boundary(ids[0])
    return doc


def _same_geometry(a, b, tol=1e-6):
    assert len(a.paths()) == len(b.paths())
    for p, q in zip(a.paths(), b.paths()):
        assert len(p.segments) == len(q.segments)
        assert p.closed == q.closed
        assert p.docx == pytest.approx(q.docx, abs=tol)
        assert p.docy == pytest.approx(q.docy, abs=tol)
        for s, t in zip(p.segments, q.segments):
            assert type(s) is type(t)
            pts = [(s.p1, t.p1), (s.p2, t.p2)]
            for attr in ("c1", "c2", "center"):
                if hasattr(s, attr):
                    pts.append((getattr(s, attr), getattr(t, attr)))
            for u, v in pts:
                assert u.x == pytest.approx(v.x, abs=tol)
                assert u.y == pytest.approx(v.y, abs=tol)
            if isinstance(s, CircularArc):
                assert s.radius == pytest.approx(t.radius, abs=tol)


@pytest.mark.parametrize("unit", ["in", "mm"])
def test_round_trip(unit, tmp_path):
    doc = _build(unit)
    f = tmp_path / "proj.svg"
    save_project(doc, str(f))
    back = load_project(str(f))

    assert back.unit == unit
    assert back.modified is False and not back.can_undo()
    _same_geometry(doc, back)
    assert back.prefs == doc.prefs
    assert [t.op for t in back.toolpaths] == [t.op for t in doc.toolpaths]
    assert [t.name for t in back.toolpaths] == [t.name for t in doc.toolpaths]
    assert [t.visible for t in back.toolpaths] == [True, True, False, True]
    for a, b in zip(doc.toolpaths, back.toolpaths):
        assert a.params == b.params
        assert a.tabs == b.tabs
        assert len(a.target_ids) == len(b.target_ids)
    assert back.nest_boundary_id == back.path_ids()[0]
    assert back.to_gcode() == doc.to_gcode()
    # all toolpaths (including hidden) match too
    assert back.to_gcode(back.toolpaths) == doc.to_gcode(doc.toolpaths)
    assert "G20" in doc.to_gcode() if unit == "in" else "G21" in doc.to_gcode()


def test_saved_file_is_valid_svg(tmp_path):
    doc = _build("mm")
    text = project_to_svg(doc)
    root = ET.fromstring(text.encode())
    vb = [float(v) for v in root.get("viewBox").split()]
    assert vb[0] == 0 and vb[1] == 0 and vb[2] > 0 and vb[3] > 0
    assert root.get("width").endswith("mm") and float(root.get("width")[:-2]) == pytest.approx(vb[2])
    # all geometry sits inside the viewBox (after the per-path translate)
    b = doc.bounds()
    assert vb[2] == pytest.approx(b[2] - b[0], rel=1e-9)
    assert vb[3] == pytest.approx(b[3] - b[1], rel=1e-9)
    assert text.count("<path>") == sum(len(t.target_ids) for t in doc.toolpaths)
    assert "<cutobject " in text and 'unit="metric"' in text


def test_saved_file_renders_as_plain_svg_import(tmp_path):
    """A viewer/old importer (no SnakeKAM awareness) sees the same shapes."""
    from snakekam.io import parse_svg
    doc = Document(unit="in")
    doc.add_path(_rect(1, 1, 2, 3))
    paths = parse_svg(project_to_svg(doc), resolution=96.0)
    assert len(paths) == 1
    b = paths[0].bounds(0.001)
    assert (b[2] - b[0], b[3] - b[1]) == pytest.approx((2, 3), abs=1e-6)


def test_plain_svg_loads_as_import(tmp_path):
    f = tmp_path / "plain.svg"
    f.write_text('<svg width="96" height="96"><rect x="0" y="0" width="96" height="48"/></svg>')
    doc = load_project(str(f))
    assert len(doc.paths()) == 1 and not doc.toolpaths
    b = doc.bounds()
    assert (b[2] - b[0], b[3] - b[1]) == pytest.approx((25.4, 12.7), abs=1e-6)
    doc = load_project(str(f), unit="in", import_dpi=48)
    b = doc.bounds()
    assert (b[2] - b[0]) == pytest.approx(2.0, abs=1e-6)


ORIGINAL_METRIC = """<?xml version='1.0'?>
<!DOCTYPE svg PUBLIC '-//W3C//DTD SVG 1.1//EN' 'http://www.w3.org/Graphics/SVG/1.1/DTD/svg11.dtd'>
<svg xmlns='http://www.w3.org/2000/svg' xmlns:xlink='http://www.w3.org/1999/xlink' width='10cm' height='5cm' viewBox='0 0 10 5'>
<metadata>
<cutobject type="profile" unit="metric" name="my%20cut" safetyheight="5" stocksurface="0" targetdepth="-3" stepover="0.4" stepdown="1.5" feedrate="600" plungerate="200" tooldiameter="0.3" roughingclearance="0" outside="true" direction="2" >
<path>path0</path>
</cutobject>
<cutobject type="drill" unit="metric" name="" safetyheight="5" stocksurface="0" targetdepth="-3" stepover="0.4" stepdown="1" feedrate="600" plungerate="200" tooldiameter="0.3" roughingclearance="0" outside="true" direction="1" center="false" spacing="0.5" >
<path>path1</path>
</cutobject>
</metadata>

<path id='path0' stroke='black' fill='none' stroke-width='0.02' d='M2 1 L6 1 L6 4 L2 4 L2 1 Z'/>
<path id='path1' stroke='black' fill='none' stroke-width='0.02' d='M7 2 Q8 1 9 2 Z'/>
</svg>"""


def test_original_format_metric():
    doc = project_from_svg(ORIGINAL_METRIC)
    assert doc.unit == "mm"
    assert [t.op for t in doc.toolpaths] == ["profile", "drill"]
    prof, drill = doc.toolpaths
    p = prof.params
    assert prof.name == "my cut"
    assert (p.safetyheight, p.targetdepth, p.stepdown) == pytest.approx((5, -3, 1.5))
    assert (p.feedrate, p.plungerate) == pytest.approx((600, 200))
    assert p.tooldiameter == pytest.approx(3.0)       # 0.3 cm -> 3 mm
    assert p.dir == 2 and p.outside is True
    assert drill.name == "unnamed operation"
    assert drill.params.spacing == pytest.approx(5.0) and drill.params.center is False
    b = doc.paths()[0].bounds(0.025)
    assert (b[2] - b[0], b[3] - b[1]) == pytest.approx((40, 30), abs=1e-3)  # 4cm x 3cm
    assert prof.result is not None and doc.to_gcode().startswith("(Generated")
    assert "G21" in doc.to_gcode()


ORIGINAL_IMPERIAL = ORIGINAL_METRIC.replace("10cm", "10in").replace("5cm", "5in") \
    .replace('unit="metric"', 'unit="imperial"')


def test_original_format_imperial_and_unit_override():
    doc = project_from_svg(ORIGINAL_IMPERIAL)
    assert doc.unit == "in"
    assert doc.toolpaths[0].params.tooldiameter == pytest.approx(0.3)
    assert doc.toolpaths[0].params.feedrate == pytest.approx(600)
    doc = project_from_svg(ORIGINAL_IMPERIAL, unit="mm")
    assert doc.unit == "mm"
    assert doc.toolpaths[0].params.tooldiameter == pytest.approx(7.62)


def test_empty_document_round_trip():
    doc = Document(unit="mm")
    back = project_from_svg(project_to_svg(doc))
    assert back.unit == "mm" and not back.paths()


def test_cli_project_and_list(tmp_path, capsys):
    doc = _build("in")
    f = tmp_path / "p.svg"
    save_project(doc, str(f))

    assert main([str(f), "--list"]) == 0
    out = capsys.readouterr().out
    assert "profile" in out and "pocket" in out and "hidden" in out

    g = tmp_path / "o.gcode"
    assert main([str(f), "-o", str(g)]) == 0
    assert g.read_bytes().decode() == doc.to_gcode()

    # explicit --op overrides the stored toolpaths
    g2 = tmp_path / "o2.gcode"
    assert main([str(f), "-o", str(g2), "--op", "follow"]) == 0
    assert g2.read_bytes().decode() != doc.to_gcode()
