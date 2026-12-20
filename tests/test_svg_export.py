from __future__ import annotations

import xml.etree.ElementTree as ET

import pytest

from makercam.document import Document
from makercam.io import export_svg, load_project, parse_svg
from tests.test_project_io import _circle, _curvy, _rect


def test_export_selected_only(tmp_path):
    doc = Document(unit="mm")
    a = doc.add_path(_rect(0, 0, 10, 20))
    b = doc.add_path(_circle(30, 5, 4))
    f = tmp_path / "e.svg"
    assert export_svg(doc, str(f), ids=[b]) == 1
    root = ET.parse(f).getroot()
    assert root.get("width").endswith("mm")
    assert len(list(root.iter("{http://www.w3.org/2000/svg}path"))) == 1
    assert "<metadata" not in f.read_text() and "makercam" not in f.read_text()
    back = load_project(str(f), unit="mm", import_dpi=25.4)
    bb = back.bounds()
    assert (bb[2] - bb[0], bb[3] - bb[1]) == pytest.approx((8, 8), abs=0.03)
    assert export_svg(doc, str(f)) == 2


def test_export_preserves_curves_and_position(tmp_path):
    doc = Document(unit="in")
    doc.add_path(_curvy())
    f = tmp_path / "c.svg"
    export_svg(doc, str(f))
    text = f.read_text()
    assert " Q" in text or "Q" in text and "C" in text
    p = parse_svg(text, resolution=96.0)[0]
    orig = doc.paths()[0].bounds(0.001)
    got = p.bounds(0.001)
    assert (got[2] - got[0], got[3] - got[1]) == pytest.approx(
        (orig[2] - orig[0], orig[3] - orig[1]), abs=1e-3)
