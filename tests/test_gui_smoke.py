"""Smoke tests for the PySide6 GUI: construct, load, select, generate, switch
units. No event loop is entered — everything is driven programmatically.
"""

from __future__ import annotations

import os

import pytest

pytest.importorskip("PySide6")

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from makercam.io import parse_svg  # noqa: E402
from makercam.cam.params import CutParams  # noqa: E402


SVG = '<svg width="72" height="72"><rect x="0" y="0" width="72" height="72"/></svg>'
SVG_TWO = (
    '<svg width="144" height="72">'
    '<rect x="0" y="0" width="72" height="72"/>'
    '<rect x="72" y="0" width="72" height="72"/>'
    "</svg>"
)


@pytest.fixture
def qapp_guard():
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    yield app


def test_main_window_loads_and_renders(qapp_guard):
    from makercam.app.main import MainWindow

    window = MainWindow()
    paths = parse_svg(SVG)
    window.load_paths(paths)

    assert len(window.doc.items()) == len(paths)
    assert len(window.canvas._source_items) == len(paths)

    pid = window.doc.path_ids()[0]
    tp = window.doc.generate("profile", CutParams(tooldiameter=0.25), [pid])
    window.canvas.set_toolpaths(window.doc.toolpaths)

    assert tp.result is not None
    assert len(window.canvas._toolpath_items) > 0


def test_selection_round_trips_through_document(qapp_guard):
    from makercam.app.main import MainWindow

    window = MainWindow()
    paths = parse_svg(SVG_TWO)
    window.load_paths(paths)

    pids = window.doc.path_ids()
    assert len(pids) == 2

    target = [pids[0]]
    # Simulate a user click by selecting the item directly (bypassing the
    # canvas's own set_selection, which is the *document -> canvas* direction
    # and intentionally suppresses the signal to avoid feedback loops).
    window.canvas._pid_to_item[pids[0]].setSelected(True)
    # canvas -> document sync happens via the selectionChanged signal, which
    # QGraphicsScene.setSelected fires synchronously.
    assert window.doc.selected_ids() == target
    assert window.canvas.selected_pids() == target

    # The document -> canvas direction: set_selection updates the canvas
    # without re-emitting (no feedback loop) and Document stays authoritative.
    window.doc.set_selection([pids[1]])
    window.canvas.set_selection(window.doc.selected_ids())
    assert window.canvas.selected_pids() == [pids[1]]


def test_generate_for_selection_adds_toolpath(qapp_guard):
    from makercam.app.main import MainWindow

    window = MainWindow()
    paths = parse_svg(SVG_TWO)
    window.load_paths(paths)

    pids = window.doc.path_ids()
    window.canvas._pid_to_item[pids[0]].setSelected(True)
    assert window.doc.selected_ids() == [pids[0]]

    window.op_combo.setCurrentText("profile")
    before = len(window.doc.toolpaths)

    params = CutParams(tooldiameter=0.25)
    tp = window.doc.generate_for_selection("profile", params)
    window.canvas.set_toolpaths(window.doc.toolpaths)

    assert len(window.doc.toolpaths) == before + 1
    assert tp.target_ids == [pids[0]]
    assert tp.result is not None


def test_generate_handler_uses_selection_or_all(qapp_guard, monkeypatch):
    """Exercise the real MainWindow.generate() branch (not just Document)."""
    from PySide6.QtWidgets import QDialog

    from makercam.app.main import MainWindow

    class FakeDialog:
        Accepted = QDialog.Accepted

        def __init__(self, *args, **kwargs):
            pass

        def exec(self):
            return QDialog.Accepted

        def params(self):
            return CutParams(tooldiameter=0.25)

    monkeypatch.setattr("makercam.app.main.CutParamsDialog", FakeDialog)

    window = MainWindow()
    paths = parse_svg(SVG_TWO)
    window.load_paths(paths)
    pids = window.doc.path_ids()

    # With a selection: only the selected path is targeted.
    window.canvas._pid_to_item[pids[0]].setSelected(True)
    window.op_combo.setCurrentText("profile")
    window.generate()
    tp = window.doc.toolpaths[-1]
    assert tp.target_ids == [pids[0]]

    # With no selection: every path is targeted.
    window.doc.clear_selection()
    window.canvas.set_selection([])
    window.generate()
    tp_all = window.doc.toolpaths[-1]
    assert tp_all.target_ids == pids


def test_unit_switch_updates_document_and_rerenders(qapp_guard):
    from makercam.app.main import MainWindow

    window = MainWindow()
    paths = parse_svg(SVG)
    window.load_paths(paths)
    window.doc.generate("profile", CutParams(tooldiameter=0.25), window.doc.path_ids())

    window.set_unit("mm")

    assert window.doc.unit == "mm"
    assert window.canvas._grid_step == window.doc.unit_profile.grid
    # re-render must not raise and must keep items in sync
    assert len(window.canvas._source_items) == len(window.doc.items())
    assert window.unit_label.text() == "Unit: mm"
