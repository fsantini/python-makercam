"""Toolpath dock: list contents, multi-select, visibility, context actions."""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt  # noqa: E402

from makercam.cam.params import CutParams  # noqa: E402
from makercam.geometry import shapes  # noqa: E402


@pytest.fixture
def win(window):
    window.doc.add_paths([shapes.rectangle(2, 2)])
    pids = window.doc.path_ids()
    window.tp1 = window.doc.generate("profile", CutParams(tooldiameter=0.25, name="outer"), pids)
    window.tp2 = window.doc.generate("drill", CutParams(tooldiameter=0.1, name="holes"), pids)
    window.refresh_all()
    return window


def test_panel_lists_toolpaths_with_details(win):
    p = win.toolpath_panel
    assert p.list.count() == 2
    rows = p.rows()
    assert rows[0].title.text() == "outer" and "Ø 0.25 in" in rows[0].sub.text()
    assert [it.data(Qt.UserRole) for it in map(p.list.item, range(2))] == [win.tp1, win.tp2]


def test_tool_name_shown_when_tool_resolves(win):
    from dataclasses import replace
    tool = win.tool_library.tools[0]
    win.tp1.params = replace(win.tp1.params, tool_id=tool.id)
    win.refresh_toolpaths()
    assert tool.name in win.toolpath_panel.rows()[0].sub.text()


def test_multi_select_sets_active_and_highlights(win):
    p = win.toolpath_panel
    p.set_selected([win.tp2, win.tp1])
    p._on_selection_changed()
    assert win.tp1.active and win.tp2.active
    p.set_selected([win.tp2])
    p._on_selection_changed()
    assert not win.tp1.active and win.tp2.active


def test_eye_toggle_hides_toolpath(win):
    row = win.toolpath_panel.rows()[0]
    row.eye.setChecked(False)
    assert win.tp1.visible is False
    assert win.toolpath_panel.rows()[0].eye.isChecked() is False


def test_buttons_emit_requests(win, monkeypatch):
    p = win.toolpath_panel
    got = []
    p.editRequested.disconnect()
    p.deleteRequested.disconnect()
    p.moveRequested.disconnect()
    p.deleteRequested.connect(lambda tp: win.doc.delete_toolpath(tp))
    p.editRequested.connect(lambda tp: got.append(("edit", tp)))
    p.moveRequested.connect(lambda tp, d: got.append(("move", d)))
    p.set_selected([win.tp1])
    p.edit_button.click()
    p.buttons["down"].click()
    assert got == [("edit", win.tp1), ("move", 1)]
    p.set_selected([win.tp1, win.tp2])
    p.delete_button.click()
    assert win.doc.toolpaths == []


def test_double_click_edit_updates_params(win, monkeypatch):
    from PySide6.QtWidgets import QDialog
    from makercam.app.params_dialog import CutParamsDialog
    monkeypatch.setattr(QDialog, "exec", lambda self: (
        self.w["tooldiameter"].setValue(0.5), QDialog.Accepted)[1])
    win.toolpath_panel.itemDoubleClicked = None
    win.toolpath_panel.list.itemDoubleClicked.emit(win.toolpath_panel.list.item(0))
    assert win.tp1.params.tooldiameter == pytest.approx(0.5)
    assert CutParamsDialog  # imported for clarity
