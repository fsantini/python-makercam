"""Smoke tests: construct the window, load, select, generate, switch units,
tool palette and docks. No event loop is entered."""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from makercam.cam.params import CutParams  # noqa: E402
from makercam.io import parse_svg  # noqa: E402

SVG_TWO = ('<svg width="144" height="72"><rect x="0" y="0" width="72" height="72"/>'
           '<rect x="72" y="0" width="72" height="72"/></svg>')


def test_window_builds_with_docks_and_palette(window):
    assert window.windowTitle().startswith("MakerCAM — Untitled")
    assert window.toolpath_panel.windowTitle() == "Toolpaths"
    assert window.properties_panel.windowTitle() == "Properties"
    assert window.simulation_panel.isHidden()
    names = [a.text() for a in window.tool_palette.bar_actions() if a.text()]
    for n in ("Select", "Node", "Pen", "Sketch", "Pan", "Tabs"):
        assert n in names
    exclusive = [window.actions[f"tool_{n}"] for n in ("select", "node", "pen", "sketch", "pan", "tab")]
    assert all(a.isCheckable() for a in exclusive)
    assert window.actions["tool_select"].isChecked()


def test_load_paths_and_generate(window):
    window.load_paths(parse_svg(SVG_TWO))
    assert len(window.doc.items()) == 2
    pid = window.doc.path_ids()[0]
    tp = window.doc.generate("profile", CutParams(tooldiameter=0.25), [pid])
    window.refresh_toolpaths()
    assert tp.result is not None and window.toolpath_panel.list.count() == 1


def test_selection_sync_to_panels(window):
    window.load_paths(parse_svg(SVG_TWO))
    pid = window.doc.path_ids()[0]
    window.doc.set_selection([pid])
    window._on_canvas_selection()
    assert window.properties_panel.stack.currentIndex() == 0
    assert window.sel_label.text() == "1 selected"


def test_unit_switch_updates_everything(window):
    window.load_paths(parse_svg(SVG_TWO))
    window.doc.generate("profile", CutParams(tooldiameter=0.25), window.doc.path_ids())
    window.set_unit("mm")
    assert window.doc.unit == "mm" and window.unit_label.text() == "mm"
    assert window.actions["unit_mm"].isChecked()


def test_dialog_defaults_adapt_to_unit_change(window):
    assert window._default_params("profile").tooldiameter == pytest.approx(0.125)
    window._last_params["profile"] = CutParams(tooldiameter=0.125, targetdepth=-0.1, name="p")
    window.set_unit("mm")
    assert window._default_params("profile").tooldiameter == pytest.approx(0.125 * 25.4)
    assert window._default_params("pocket").tooldiameter == pytest.approx(5.0)


def test_settings_persist_theme_and_recent(window, tmp_path):
    window.set_theme("light")
    window._add_recent("/tmp/a.svg")
    window._save_settings()
    assert window.settings.value("theme") == "light"
    assert window.recent_files()[0] == "/tmp/a.svg"
    window.set_theme("dark")


