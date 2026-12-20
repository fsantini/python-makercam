"""Tool library editor dialog + window integration (isolated $MAKERCAM_TOOLS)."""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QDialog  # noqa: E402

from makercam.app.tool_library import ToolLibraryDialog  # noqa: E402
from makercam.toolbase import Tool, ToolLibrary  # noqa: E402


@pytest.fixture
def lib(tmp_path):
    return ToolLibrary([Tool("A", 3.0, "mm", id="a"), Tool("B", 0.25, "in", id="b")],
                       tmp_path / "t.json")


def test_editor_edit_add_duplicate_delete_move_save(qapp, lib):
    d = ToolLibraryDialog(lib, "mm")
    assert d.list.count() == 2
    d.name.setText("Renamed")
    d.name.textEdited.emit("Renamed")
    d.diameter.setValue(4.0)
    d.stepover.setValue(55)
    d.add_tool()
    assert d.list.count() == 3
    d.duplicate_tool()
    assert d.list.count() == 4
    d.delete_tool()
    d.list.setCurrentRow(2)
    d.move_tool(-1)
    d.accept()
    assert lib.tools[0].name == "Renamed" and lib.tools[0].diameter == 4.0
    assert lib.tools[0].stepover == pytest.approx(0.55)
    assert len(lib) == 3 and lib.path.exists()
    assert ToolLibrary.load(lib.path).tools[0].name == "Renamed"


def test_editor_unit_switch_converts(qapp, lib):
    d = ToolLibraryDialog(lib, "mm")
    d.unit.setCurrentText("in")
    d._on_unit_changed()
    assert d.tools[0].unit == "in" and d.tools[0].diameter == pytest.approx(3.0 / 25.4)
    assert d.diameter.value() == pytest.approx(3.0 / 25.4, abs=1e-5)


def test_editor_cancel_leaves_library(qapp, lib):
    d = ToolLibraryDialog(lib, "mm")
    d.delete_tool()
    d.reject()
    assert len(lib) == 2


def test_import_from_toolpath(window, accept_dialogs):
    from makercam.geometry import shapes
    window.doc.add_paths([shapes.rectangle(2, 2)])
    tp = window.run_cam_op("profile")
    d = ToolLibraryDialog(window.tool_library, "in", window.doc.toolpaths)
    n = d.list.count()
    t = d.import_from_toolpath(tp)
    assert d.list.count() == n + 1 and t.diameter == tp.params.tooldiameter


def test_window_loads_library_and_edits(window, monkeypatch, tmp_path):
    assert len(window.tool_library) >= 1           # defaults when no file
    assert window.actions["tool_library"] is not None
    monkeypatch.setattr(QDialog, "exec", lambda self: (self.add_tool(), self.accept(), QDialog.Accepted)[2])
    n = len(window.tool_library)
    window.edit_tool_library()
    assert len(window.tool_library) == n + 1
    assert (tmp_path / "tools.json").exists()


def test_corrupt_library_reported_not_overwritten(qapp, tmp_path, monkeypatch, messages):
    from PySide6.QtCore import QSettings
    from makercam.app.main import MainWindow
    bad = tmp_path / "tools.json"
    bad.write_text("{not json")
    monkeypatch.setenv("MAKERCAM_TOOLS", str(bad))
    w = MainWindow(settings=QSettings(str(tmp_path / "s.ini"), QSettings.IniFormat))
    assert messages and "Tool library" in messages[-1][1]
    assert w.tool_library.path != bad and bad.read_text() == "{not json"
    w.doc.modified = False
    w.close()


def test_tool_applied_through_window_flow(window, monkeypatch):
    from makercam.geometry import shapes
    window.doc.add_paths([shapes.rectangle(2, 2)])
    tool = window.tool_library.tools[0]

    def fake_exec(self):
        self.tool_combo.setCurrentIndex(1)
        return QDialog.Accepted
    monkeypatch.setattr(QDialog, "exec", fake_exec)
    tp = window.run_cam_op("pocket")
    assert tp.params.tool_id == tool.id
    t = tool.converted("in")
    assert tp.params.tooldiameter == pytest.approx(t.diameter)
