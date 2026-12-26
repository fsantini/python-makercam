"""MainWindow behaviour: actions, ops from dialog defaults, undo/redo, files, nesting."""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QDialog, QFileDialog  # noqa: E402

from snakekam.app.params_dialog import OPS  # noqa: E402
from snakekam.geometry import shapes  # noqa: E402


def _highlight(canvas):
    return canvas._highlight_tid


def add_square(w, x=0.0, y=0.0, size=2.0, select=True):
    ids = w.doc.add_paths([shapes.rectangle(size, size, (x, y))], select=select)
    w.refresh_all()
    return ids[0]


def test_actions_exist_with_icons_and_shortcuts(window):
    a = window.actions
    for key in ("new", "open", "import_svg", "save", "save_as", "export_selection",
                "export_gcode", "background", "undo", "redo", "cut", "copy", "paste",
                "duplicate", "delete", "select_all", "scale", "rotate", "skew",
                "mirror_h", "mirror_v", "separate", "reverse", "origin", "prefs",
                "profile", "pocket", "follow", "drill", "add_tabs", "remove_tabs",
                "recalc_all", "recalc_selected", "batch", "tool_library", "nest_boundary",
                "nest_start", "zoom_in", "zoom_out", "fit", "show_grid", "simulate",
                "insert_circle", "insert_star", "tool_select", "tool_tab"):
        assert key in a, key
    for key in ("new", "open", "save", "undo", "copy", "profile", "tool_pen", "zoom_in"):
        assert not a[key].icon().isNull(), key
    assert a["save"].shortcut().toString() == "Ctrl+S"
    assert "(V)" in a["tool_select"].toolTip()
    assert window.tool_palette.objectName() == "toolPalette"
    assert window.command_bar.findChild(type(window._insert_button), "primary") is not None


def test_enabled_states_follow_document(window):
    a = window.actions
    assert not a["undo"].isEnabled() and not a["delete"].isEnabled()
    assert not a["profile"].isEnabled() and not a["export_gcode"].isEnabled()
    pid = add_square(window)
    assert a["delete"].isEnabled() and a["profile"].isEnabled() and a["undo"].isEnabled()
    assert a["undo"].text().startswith("Undo")
    assert not a["paste"].isEnabled()
    window.copy()
    assert a["paste"].isEnabled()
    window.doc.clear_selection()
    window.refresh_all()
    assert not a["delete"].isEnabled()
    assert pid in window.doc.path_ids()


@pytest.mark.parametrize("op", OPS)
def test_each_op_from_dialog_defaults_creates_toolpath(window, accept_dialogs, op):
    add_square(window)
    tp = window.run_cam_op(op)
    assert tp is not None and tp in window.doc.toolpaths
    assert tp.result is not None and tp.result.processed
    assert tp.name == window.doc.toolpaths[0].name
    assert window.toolpath_panel.list.count() == 1
    assert window.actions["export_gcode"].isEnabled()


def test_cam_validation_messages(window, accept_dialogs, messages):
    window.run_cam_op("profile")
    assert messages[-1][2] == "Please select at least one closed path"
    window.doc.add_paths([_open_path()])
    window.refresh_all()
    window.run_cam_op("pocket")
    assert messages[-1][2] == "Please select at least one closed path"
    window.run_cam_op("follow")        # open path selected -> allowed
    assert window.doc.toolpaths
    window.doc.clear_selection()
    window.run_cam_op("follow")
    assert messages[-1][2] == "Please select at least one path"


def _open_path():
    from snakekam.geometry.path import Path
    from snakekam.geometry.segments import Line
    from snakekam.geometry.vec import Vec2
    return Path(segments=[Line(Vec2(0, 0), Vec2(1, 1))], closed=False)


def test_open_paths_deselected_for_profile(window, accept_dialogs):
    sq = add_square(window)
    op = window.doc.add_paths([_open_path()], select=False)[0]
    window.doc.set_selection([sq, op])
    tp = window.run_cam_op("profile")
    assert tp.target_ids == [sq]
    assert window.doc.selected_ids() == [sq]


def test_undo_redo_wiring(window, accept_dialogs):
    add_square(window)
    n = len(window.doc.path_ids())
    window.duplicate()
    assert len(window.doc.path_ids()) == n + 1
    assert window.actions["undo"].text() == "Undo Duplicate"
    window.undo()
    assert len(window.doc.path_ids()) == n
    assert window.actions["redo"].isEnabled()
    window.redo()
    assert len(window.doc.path_ids()) == n + 1


@pytest.mark.parametrize("kind", ["circle", "ellipse", "rectangle", "rounded_rectangle",
                                  "polygon", "star"])
def test_insert_shape_adds_selected_path(window, accept_dialogs, kind):
    before = len(window.doc.path_ids())
    ids = window.insert_shape(kind)
    assert len(ids) == 1 and len(window.doc.path_ids()) == before + 1
    assert window.doc.selected_ids() == ids


def test_edit_transforms(window, accept_dialogs):
    pid = add_square(window, size=2.0)
    window.mirror(True)
    window.move_to_origin()
    b = window.doc.bounds([pid])
    assert (b[0], b[1]) == pytest.approx((0, 0), abs=1e-6)
    window.scale_dialog()   # defaults: 100 % -> unchanged
    b2 = window.doc.bounds([pid])
    assert b2[2] - b2[0] == pytest.approx(2.0, abs=1e-3)
    window.rotate_dialog()
    window.skew_dialog()
    window.delete()
    assert window.doc.path_ids() == []


def test_properties_edit_moves_and_scales(window):
    pid = add_square(window, size=2.0)
    window._on_position_edited(5.0, 3.0)
    b = window.doc.bounds([pid])
    assert (b[0], b[1]) == pytest.approx((5.0, 3.0), abs=1e-6)
    window._on_size_edited(4.0, 4.0)
    b = window.doc.bounds([pid])
    assert (b[2] - b[0], b[3] - b[1]) == pytest.approx((4.0, 4.0), abs=1e-3)
    assert (b[0], b[1]) == pytest.approx((5.0, 3.0), abs=1e-6)
    pp = window.properties_panel
    assert pp.stack.currentIndex() == 0 and pp.w.value() == pytest.approx(4.0, abs=1e-3)
    window.doc.clear_selection()
    window.refresh_all()
    assert pp.stack.currentIndex() == 1


def test_preferences_round_trip(window, accept_dialogs):
    from snakekam.app.dialogs import PreferencesDialog
    dlg = PreferencesDialog(window.doc, window)
    dlg.dpi.setValue(72)
    dlg.snap_grid.setChecked(True)
    dlg.precision.setValue(3)
    dlg.tolerance.setValue(0.002)
    dlg.nest_bitmap.setValue(150)
    dlg.separate.setChecked(True)
    dlg.arc_fitting.setChecked(False)
    window.apply_preferences(dlg)
    p = window.doc.prefs
    assert (p.import_dpi, p.snap_to_grid, p.precision, p.tolerance, p.nest_bitmap_size,
            p.separate_toolpaths, p.arc_fitting) == (72, True, 3, 0.002, 150, True, False)
    # reopening shows the stored values
    dlg2 = PreferencesDialog(window.doc, window)
    assert dlg2.dpi.value() == 72 and dlg2.precision.value() == 3


def test_export_gcode_has_crlf(window, accept_dialogs, tmp_path, monkeypatch):
    add_square(window)
    window.run_cam_op("profile")
    out = tmp_path / "o.gcode"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(lambda *a, **k: (str(out), "")))
    window.export_gcode()
    data = out.read_bytes()
    assert b"G20" in data and b"\r\n" in data and b"\n" not in data.replace(b"\r\n", b"")


def test_export_without_toolpath_warns(window, messages):
    window.export_gcode()
    assert "generate a toolpath" in messages[-1][2].lower()


def test_save_open_round_trip_and_title(window, accept_dialogs, tmp_path, monkeypatch):
    add_square(window)
    window.run_cam_op("pocket")
    assert window.isWindowModified()
    path = tmp_path / "proj.svg"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(lambda *a, **k: (str(path), "")))
    assert window.save()
    assert not window.isWindowModified()
    assert "proj.svg" in window.windowTitle()
    assert str(path) in window.recent_files()
    window.new_document()
    assert window.doc.path_ids() == [] and window.current_file is None
    assert window.open_file(str(path))
    assert len(window.doc.path_ids()) == 1 and window.doc.toolpaths[0].op == "pocket"
    assert window.current_file == str(path)


def test_open_plain_svg_does_not_adopt_filename(window, tmp_path):
    svg = tmp_path / "plain.svg"
    svg.write_text('<svg width="72" height="72"><rect width="72" height="72"/></svg>')
    assert window.open_file(str(svg))
    assert len(window.doc.path_ids()) == 1 and window.current_file is None


def test_import_svg_is_one_undo_step(window, tmp_path):
    svg = tmp_path / "two.svg"
    svg.write_text('<svg width="144" height="72"><rect width="72" height="72"/>'
                   '<rect x="72" width="72" height="72"/></svg>')
    ids = window.import_svg(str(svg))
    assert len(ids) == 2 and window.doc.selected_ids() == ids
    window.undo()
    assert window.doc.path_ids() == []


def test_confirm_on_unsaved_new(window, messages):
    add_square(window)
    window.new_document()          # fake dialog answers Discard
    assert messages[-1][0] == "question"
    assert window.doc.path_ids() == []


def test_new_window_defaults_to_mm(qapp, tmp_path, monkeypatch, messages):
    from PySide6.QtCore import QRectF, QSettings
    from snakekam.app.main import MainWindow
    monkeypatch.setenv("SNAKEKAM_TOOLS", str(tmp_path / "tools.json"))
    w = MainWindow(settings=QSettings(str(tmp_path / "s.ini"), QSettings.IniFormat))
    assert w.doc.unit == "mm" and w.unit_buttons["mm"].isChecked()
    assert w._default_params("profile").tooldiameter == 5.0
    w.show()
    qapp.processEvents()
    w.canvas.fit_view()         # an empty document shows a usable area, not 10 mm
    view = w.canvas.mapToScene(w.canvas.viewport().rect()).boundingRect()
    assert view.contains(QRectF(1, 1, 98, 98))
    w.new_document()
    assert w.doc.unit == "mm"
    w.close()


def test_unit_toggle_converts(window, accept_dialogs):
    add_square(window, size=1.0)
    tp = window.run_cam_op("profile")
    d = tp.params.tooldiameter
    window.set_unit("mm")
    b = window.doc.bounds()
    assert b[2] - b[0] == pytest.approx(25.4, abs=1e-3)
    assert tp.params.tooldiameter == pytest.approx(d * 25.4)
    assert window.unit_buttons["mm"].isChecked() and window.unit_label.text() == "mm"
    window.undo()
    assert window.doc.unit == "in" and window.unit_buttons["in"].isChecked()
    # remembered params convert as well
    window.set_unit("mm")
    assert window._default_params("profile").tooldiameter == pytest.approx(d * 25.4)


def test_toolpath_panel_flow(window, accept_dialogs):
    add_square(window)
    t1 = window.run_cam_op("profile")
    t2 = window.run_cam_op("drill")
    panel = window.toolpath_panel
    assert panel.list.count() == 2
    panel.set_selected([t1, t2])
    panel._on_selection_changed()
    assert t1.active and t2.active and _highlight(window.canvas) == t1.id
    window.move_toolpath(t1, 1)
    assert window.doc.toolpaths[1] is t1
    window.set_toolpath_visible(t2, False)
    assert not t2.visible
    window.duplicate_toolpath(t1)
    assert len(window.doc.toolpaths) == 3
    window.delete_toolpath(t2)
    assert t2 not in window.doc.toolpaths


def test_tabs_batch_recalc(window, accept_dialogs, messages):
    add_square(window)
    window.add_tabs_dialog()
    assert "calculated profile" in messages[-1][2]
    tp = window.run_cam_op("profile")
    window.add_tabs_dialog()
    assert tp.tabs
    window.remove_tabs()
    assert not tp.tabs
    window.recalculate(False)
    window.recalculate(True)
    # batch: nothing changed by default (no field ticked)
    d = tp.params.tooldiameter
    window.batch_dialog()
    assert tp.params.tooldiameter == d


@pytest.mark.parametrize("unit, size", [("mm", 100.0), ("in", 4.0)])
def test_default_tabs_hold_the_part(window, accept_dialogs, messages, unit, size):
    window.set_unit(unit)
    add_square(window, size=size)
    tp = window.run_cam_op("profile")
    window.add_tabs_dialog()
    left = [t.width - tp.params.tooldiameter for t in tp.tabs[0]]
    assert len(left) >= 2 and left == pytest.approx([5.0 if unit == "mm" else 0.25] * len(left))
    assert not messages


def test_tabs_that_do_not_fit_are_reported(window, accept_dialogs, messages, monkeypatch):
    from snakekam.app.dialogs import TabsDialog
    monkeypatch.setattr(TabsDialog, "values", lambda self: (5.0, 50.0, 0.1))
    add_square(window)
    window.run_cam_op("profile")
    window.add_tabs_dialog()
    assert "too short" in messages[-1][2]


def test_batch_applies_only_ticked_fields(window, monkeypatch):
    add_square(window)
    tp = window.run_cam_op.__self__.doc  # noqa: F841 (keep window used)
    from snakekam.app import main as m
    from snakekam.app.dialogs import BatchDialog

    def fake_exec(self):
        self.checks["feedrate"].setChecked(True)
        self.widgets["feedrate"].setValue(77)
        return QDialog.Accepted
    monkeypatch.setattr(QDialog, "exec", lambda self: QDialog.Accepted)
    t = window.run_cam_op("profile")
    tool = t.params.tooldiameter
    monkeypatch.setattr(BatchDialog, "exec", fake_exec)
    window.batch_dialog()
    assert t.params.feedrate == 77 and t.params.tooldiameter == tool
    assert m  # silence


def test_nest_boundary_messages_and_run(window, accept_dialogs, messages):
    window.set_nest_boundary()
    assert not window.actions["nest_boundary"].isEnabled()
    window.start_nesting()
    assert "material boundary" in messages[-1][2]
    board = add_square(window, 0, 0, 10.0)
    window.doc.set_selection([board])
    window.set_nest_boundary()
    assert window.doc.nest_boundary_id == board
    pa = add_square(window, 20, 0, 1.0)
    pb = add_square(window, 20, 5, 1.0)
    window.doc.set_selection([pa])
    window.run_cam_op("profile")
    window.doc.set_selection([pb])
    window.run_cam_op("profile")
    res = window.start_nesting(options=dict(angles=1, gap=0.0, group_overlapping=False,
                                            group_profiles=False))
    # exec is patched to Accepted without running; run the worker path directly:
    assert res is None
    from snakekam.app.dialogs import NestProgressDialog
    dlg = NestProgressDialog(window.doc, dict(angles=1, gap=0.0, group_overlapping=False,
                                               group_profiles=False), window)
    dlg.worker.run()                       # synchronous
    assert dlg.result is not None and dlg.error is None
    window.apply_nest_result(dlg.result)
    assert "material used" in window.statusBar().currentMessage()
    b = window.doc.bounds([pa])
    assert -1e-6 <= b[0] and b[2] <= 10 + 1e-6


def test_nest_worker_thread(window, qapp):
    from PySide6.QtCore import QCoreApplication
    from snakekam.app.dialogs import NestWorker
    board = add_square(window, 0, 0, 10.0, select=False)
    window.doc.set_nest_boundary(board)
    ids = [add_square(window, 20 + 3 * i, 0, 1.0, select=False) for i in range(2)]
    for i in ids:
        window.doc.generate("profile", window._default_params("profile"), [i])
    w = NestWorker(window.doc, dict(angles=1, gap=0.0, group_overlapping=False,
                                    group_profiles=False))
    out = []
    w.succeeded.connect(out.append)
    w.start()
    assert w.wait(60000)
    QCoreApplication.processEvents()
    assert out and out[0].parts


def test_nest_error_reported(window, messages):
    from snakekam.app.dialogs import NestProgressDialog
    dlg = NestProgressDialog(window.doc, {}, window)
    dlg.worker.run()
    assert dlg.error and dlg.result is None


def test_simulation_flow(window, accept_dialogs):
    window.simulate()
    assert window.viewer is None
    add_square(window)
    window.run_cam_op("profile")
    window.simulate()
    viewer = window.viewer
    assert viewer.isVisible() and viewer.isWindow()
    assert viewer.panel.readout_label.text().startswith("X")
    moves = viewer.simulation.move_count
    window.run_cam_op("drill")
    window._update_viewer()
    assert viewer.simulation.move_count != moves
    window.close()
    assert not viewer.isVisible()


def test_theme_toggle(window):
    from snakekam.app import theme
    window.toggle_theme()
    assert theme.current().name == "light"
    window.toggle_theme()
    assert theme.current().name == "dark"


def test_view_toggles_and_tool_switch(window):
    window.actions["show_grid"].setChecked(False)
    window.actions["tool_pen"].trigger()
    assert window.canvas.tool == "pen" and window.actions["tool_pen"].isChecked()
    window.canvas.set_tool("pan")
    assert window.actions["tool_pan"].isChecked()


def test_background_dialog_sets_image(window, tmp_path):
    from PySide6.QtGui import QImage
    img = tmp_path / "x.png"
    QImage(10, 10, QImage.Format_RGB32).save(str(img))
    window.set_background(str(img), 50.0, 0.4)
    assert window.canvas.background_image()["px_per_unit"] == 50.0
    window.set_background(None, 1, 1)
    assert window.canvas.background_image() is None


def test_status_widgets(window):
    window._on_cursor(1.0, 2.0)
    assert "1.0" in window.cursor_label.text()
    add_square(window)
    assert window.sel_label.text() == "1 selected"


def test_insert_lands_in_visible_center(window, accept_dialogs):
    window.resize(1000, 700)
    window.show()
    ids = window.insert_shape("circle")
    b = window.doc.bounds(ids)
    cx, cy = window._view_center()
    assert (b[0] + b[2]) / 2 == pytest.approx(cx, abs=1e-3)
    assert (b[1] + b[3]) / 2 == pytest.approx(cy, abs=1e-3)
