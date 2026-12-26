"""Dialog classes: CAM params (AS3 fields/defaults), tool combo, shapes, tabs, export."""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QComboBox  # noqa: E402

from snakekam.app.dialogs import (BackgroundDialog, BatchDialog, ExportGcodeDialog,  # noqa: E402
                                  ShapeDialog, TabsDialog)
from snakekam.app.params_dialog import CutParamsDialog, OP_FIELDS, OPS  # noqa: E402
from snakekam.cam.params import default_params  # noqa: E402
from tests._helpers import cut_params  # noqa: E402
from snakekam.geometry import shapes  # noqa: E402
from snakekam.toolbase import Tool, ToolLibrary  # noqa: E402


@pytest.fixture
def lib(tmp_path):
    return ToolLibrary([Tool("A", 3.0, "mm", feedrate=900, plungerate=300, stepover=0.3,
                             stepdown=1.2, safetyheight=6, id="a"),
                        Tool("B", 0.25, "in", feedrate=40, plungerate=12, stepover=0.5,
                             stepdown=0.06, safetyheight=0.2, id="b")],
                       tmp_path / "tools.json")


def test_as3_defaults():
    p = default_params("profile", "in")
    assert (p.tooldiameter, p.targetdepth, p.safetyheight, p.stepdown) == (0.125, -0.76, 0.125, 0.03125)
    assert (p.feedrate, p.plungerate, p.stepover) == (30, 10, 0.4)
    m = default_params("pocket", "mm")
    assert (m.tooldiameter, m.targetdepth, m.safetyheight, m.stepdown, m.feedrate, m.plungerate) == \
        (5, -10, 15, 1.5, 1500, 800)


@pytest.mark.parametrize("op", OPS)
def test_dialog_shows_only_op_fields_and_roundtrips(qapp, op):
    d = CutParamsDialog(op, default_params(op, "mm"), default_name=f"{op} 1")
    assert list(d.w) == [k for k, _, _ in OP_FIELDS[op]]
    p = d.params()
    ref = default_params(op, "mm")
    for k in d.w:
        assert getattr(p, k) == pytest.approx(getattr(ref, k)), k
    assert p.name == f"{op} 1"


def test_stepover_is_percent_and_drill_spacing(qapp):
    d = CutParamsDialog("pocket", default_params("pocket", "in"))
    assert d.w["stepover"].value() == pytest.approx(40.0)
    d.w["stepover"].setValue(25)
    assert d.params().stepover == pytest.approx(0.25)
    dr = CutParamsDialog("drill", default_params("drill", "in"))
    assert not dr.w["spacing"].isEnabled()
    dr.w["center"].setCurrentIndex(1)
    assert dr.w["spacing"].isEnabled() and dr.params().center is False


def test_tool_combo_fills_and_marks_modified(qapp, lib):
    d = CutParamsDialog("pocket", default_params("pocket", "mm"), library=lib)
    assert d.tool_combo.itemText(0) == "Custom" and d.tool_combo.count() == 3
    d.tool_combo.setCurrentIndex(1)               # tool A (3 mm)
    p = d.params()
    assert p.tool_id == "a" and p.tooldiameter == 3.0 and p.feedrate == 900
    assert p.stepover == pytest.approx(0.3) and p.stepdown == pytest.approx(1.2)
    assert d.modified_label.text() == ""
    d.w["feedrate"].setValue(1000)
    assert "modified" in d.modified_label.text() and d.params().tool_id == "a"
    # library untouched
    assert lib.get("a").feedrate == 900
    d.tool_combo.setCurrentIndex(2)               # inch tool converted to mm
    assert d.params().tooldiameter == pytest.approx(6.35)
    d.tool_combo.setCurrentIndex(0)
    assert d.params().tool_id is None


def test_edit_preselects_tool_and_save_as_new(qapp, lib):
    p = cut_params(unit="mm", tool_id="b", tooldiameter=6.35, name="x")
    d = CutParamsDialog("profile", p, library=lib, editing=True)
    assert d.tool_combo.currentData() == "b"
    d.w["tooldiameter"].setValue(4.0)
    tool = d.save_tool_as("Mine")
    assert tool is not None and lib.get(tool.id).diameter == 4.0 and lib.get(tool.id).unit == "mm"
    assert d.tool_combo.currentData() == tool.id
    assert (lib.path).exists()


def test_shape_dialog_fields_and_paths(qapp):
    d = ShapeDialog("rounded_rectangle", "mm")
    assert d.values() == pytest.approx({"width": 10.0, "height": 10.0, "radius": 2.0})
    path = d.make_path((10, 10))
    b = path.bounds(0.01)
    assert (b[0], b[1], b[2], b[3]) == pytest.approx((5, 5, 15, 15), abs=1e-6)
    s = ShapeDialog("star", "in")
    assert s.values() == {"points": 6, "radius": 1.0, "pointiness": 50.0}
    assert s.make_path((0, 0)).closed
    assert ShapeDialog("polygon", "in").values()["sides"] == 6


def test_tabs_dialog_defaults(qapp):
    assert TabsDialog("in").values() == (5.0, 0.25, 0.25)
    assert TabsDialog("mm").values() == (100.0, 5.0, 2.0)


def test_batch_dialog_only_ticked(qapp):
    d = BatchDialog(default_params("pocket", "in"))
    assert d.changes() == {}
    d.checks["stepover"].setChecked(True)
    d.widgets["stepover"].setValue(60)
    d.checks["dir"].setChecked(True)
    d.widgets["dir"].setCurrentIndex(1)
    assert d.changes() == {"stepover": pytest.approx(0.6), "dir": 2}


def test_export_dialog_lists_processed_and_previews(window):
    window.doc.add_paths([shapes.rectangle(2, 2)])
    a = window.doc.generate("profile", default_params("profile", "in"), window.doc.path_ids())
    b = window.doc.generate("drill", default_params("drill", "in"), window.doc.path_ids())
    d = ExportGcodeDialog(window.doc, window)
    assert d.list.count() == 2 and d.post.currentText() == "Standard G-Code"
    assert len(d.selected_toolpaths()) == 2 and "lines" in d.preview.text()
    d.list.item(1).setCheckState(d.list.item(1).checkState().__class__.Unchecked)
    assert d.selected_toolpaths() == [a]
    assert b not in d.selected_toolpaths() and d.gcode().count("\n") > 3


def test_background_dialog_values(qapp):
    d = BackgroundDialog("mm", {"filename": "f.png", "px_per_unit": 10.0, "opacity": 0.25})
    assert d.values() == ("f.png", 10.0, pytest.approx(0.25))
    d._remove()
    assert d.values()[0] is None


def test_about_matches_package_metadata(window, accept_dialogs):
    import re
    from pathlib import Path
    import snakekam
    from snakekam.app.dialogs import AboutDialog
    window.actions["about"].trigger()
    text = AboutDialog(window).text.text()
    root = Path(__file__).parent.parent
    pyproject = (root / "pyproject.toml").read_text(encoding="utf-8")
    notice = (root / "NOTICE").read_text(encoding="utf-8")
    assert f'version = "{snakekam.__version__}"' in pyproject and snakekam.__version__ in text
    assert re.findall(r'\{ name = "([^"]+)"', pyproject) == [a[0] for a in snakekam.__authors__]
    assert snakekam.__copyright__ in notice and snakekam.__copyright__ in text
    for name, mail, _ in snakekam.__authors__:
        assert name in text and mail in text and mail in pyproject
