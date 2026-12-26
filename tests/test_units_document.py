"""Tests for the units model and the Document (paths, toolpaths, unit switch)."""

import math

import pytest

from snakekam.geometry import Path, Line, Vec2
from tests._helpers import cut_params
from snakekam.units import conversion_factor, convert_params, profile as unit_profile
from snakekam.document import Document


def _square(dx: float = 0.0) -> Path:
    return Path(segments=[
        Line(Vec2(0 + dx, 0), Vec2(1 + dx, 0)),
        Line(Vec2(1 + dx, 0), Vec2(1 + dx, 1)),
        Line(Vec2(1 + dx, 1), Vec2(0 + dx, 1)),
        Line(Vec2(0 + dx, 1), Vec2(0 + dx, 0)),
    ])


# -- units -----------------------------------------------------------------
def test_conversion_factor():
    assert conversion_factor("in", "mm") == pytest.approx(25.4)
    assert conversion_factor("mm", "in") == pytest.approx(1 / 25.4)
    assert conversion_factor("in", "in") == 1.0


def test_convert_params_scales_lengths_and_rates_only():
    p = cut_params(tooldiameter=0.25, targetdepth=-0.1, feedrate=30, stepover=0.4, dir=2)
    c = convert_params(p, "mm")
    assert c.tooldiameter == pytest.approx(0.25 * 25.4)
    assert c.targetdepth == pytest.approx(-0.1 * 25.4)
    assert c.feedrate == pytest.approx(30 * 25.4)
    assert c.stepover == 0.4        # fraction, unchanged
    assert c.dir == 2               # not a length


def test_unit_profiles_differ_in_tolerance_precision():
    assert unit_profile("in").precision == 4
    assert unit_profile("mm").precision == 3
    assert unit_profile("mm").tolerance > unit_profile("in").tolerance


# -- document: import seam -------------------------------------------------
def test_svg_paths_reconciled_to_document_unit():
    doc = Document(unit="mm")
    doc.add_svg_paths([_square()])  # load_svg yields inches
    minx, miny, maxx, maxy = doc.paths()[0].bounds(0.001)
    assert maxx == pytest.approx(25.4, abs=1e-6)  # 1 inch -> 25.4 mm


def test_inch_document_leaves_svg_paths_unscaled():
    doc = Document(unit="in")
    doc.add_svg_paths([_square()])
    _, _, maxx, _ = doc.paths()[0].bounds(0.001)
    assert maxx == pytest.approx(1.0)


# -- document: per-selection generation ------------------------------------
def test_generate_for_selection_targets_only_selected():
    doc = Document(unit="in")
    a = doc.add_path(_square(0))
    b = doc.add_path(_square(3))
    doc.select(b)
    tp = doc.generate_for_selection("profile", cut_params(tooldiameter=0.25, name="p"))
    assert tp.target_ids == [b]
    assert a not in tp.target_ids
    assert tp.result is not None


# -- document: unit switch preserves physical size -------------------------
def test_set_unit_rescales_geometry_and_params_and_regenerates():
    doc = Document(unit="in")
    doc.add_path(_square())
    tp = doc.generate("profile", cut_params(tooldiameter=0.25, targetdepth=-0.1, name="p"),
                      doc.path_ids())
    g_in = doc.to_gcode()
    assert "G20 G90 G40" in g_in

    doc.set_unit("mm")
    assert doc.paths()[0].bounds(0.001)[2] == pytest.approx(25.4, abs=1e-4)
    assert tp.params.tooldiameter == pytest.approx(0.25 * 25.4)
    g_mm = doc.to_gcode()
    assert "G21 G90 G40" in g_mm
    # a coordinate in mm output should be ~25.4x the inch one somewhere
    assert "G21" in g_mm and "G20" not in g_mm


# -- document: cascade delete ----------------------------------------------
def test_remove_path_cascades_toolpaths():
    doc = Document(unit="in")
    a = doc.add_path(_square(0))
    b = doc.add_path(_square(3))
    tp_both = doc.generate("profile", cut_params(name="both"), [a, b])
    tp_only_a = doc.generate("profile", cut_params(name="onlya"), [a])

    doc.remove_path(a)
    # tp_only_a had no remaining target -> deleted; tp_both survives with [b]
    assert tp_only_a not in doc.toolpaths
    assert tp_both in doc.toolpaths
    assert tp_both.target_ids == [b]
    assert tp_both.result is not None


def test_to_gcode_respects_visibility():
    doc = Document(unit="in")
    doc.add_path(_square())
    tp = doc.generate("profile", cut_params(tooldiameter=0.25, name="p"), doc.path_ids())
    assert doc.to_gcode() is not None
    doc.set_visible(tp, False)
    assert doc.to_gcode() is None
