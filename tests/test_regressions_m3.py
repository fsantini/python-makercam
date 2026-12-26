"""Regressions found during milestone-3 integration (end-to-end CLI checks)."""

import math
import time

from tests._helpers import pocket, profile, follow
from snakekam.cam.arcfit import fit_arcs
from tests._helpers import cut_params
from snakekam.geometry import Line, Path, Vec2, CircularArc
from snakekam.io.svg_import import parse_svg

PLATE = """<svg xmlns="http://www.w3.org/2000/svg" width="4in" height="3in" viewBox="0 0 384 288">
<path d="M10 10 H374 V278 H10 Z M150 100 A40 40 0 1 0 230 100 A40 40 0 1 0 150 100 Z"/></svg>"""


def test_svg_semicircles_import_as_full_circle():
    """Two 180-degree SVG arcs: CircularArc can't represent >=180 deg, so the
    importer must split them, otherwise the hole collapses to a sliver."""
    paths = parse_svg(PLATE, resolution=96)
    hole = paths[1]
    assert all(isinstance(s, CircularArc) for s in hole.segments)
    b = hole.bounds(0.001)
    assert (b[2] - b[0]) == (b[3] - b[1]) == __import__("pytest").approx(80 / 96, abs=2e-3)
    cut = profile(paths, cut_params(), tolerance=0.001)
    assert len(cut.rootpath.get_children()) == 2          # outer + hole


def test_pocket_rings_do_not_blow_up():
    """Rings are offset from the original region (cumulative), not from the
    previous ring — re-offsetting doubled the vertex count every pass."""
    paths = parse_svg(PLATE, resolution=96)
    t = time.time()
    cut = pocket(paths, cut_params(), tolerance=0.001)
    assert time.time() - t < 2.0
    assert max(len(l.seglist) for l in cut.rootpath.get_children()) < 400


def test_arcfit_scales_on_dense_loops():
    n = 4000
    pts = [Vec2(10 * math.cos(2 * math.pi * i / n), 10 * math.sin(2 * math.pi * i / n) * 0.7)
           for i in range(n)]
    p = Path([Line(pts[i], pts[(i + 1) % n]) for i in range(n)], closed=True)
    cut = follow([p], cut_params(), tolerance=0.001)
    t = time.time()
    fit_arcs(cut, 0.001)
    assert time.time() - t < 5.0
    assert len(cut.rootpath.get_children()[0].seglist) < n


def test_background_image_persists_in_project(tmp_path):
    from snakekam.document import Document
    from snakekam.io import save_project, load_project
    doc = Document("in")
    doc.prefs.background = {"filename": "/x/trace.png", "px_per_unit": 96.0,
                            "opacity": 0.4, "origin": (1.0, 2.0)}
    f = tmp_path / "p.svg"
    save_project(doc, str(f))
    again = load_project(str(f))
    assert again.prefs.background["filename"] == "/x/trace.png"
    again.set_unit("mm")
    assert again.prefs.background["px_per_unit"] == __import__("pytest").approx(96 / 25.4)
