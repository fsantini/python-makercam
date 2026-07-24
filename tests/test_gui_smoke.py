"""Smoke test for the PySide6 GUI: construct, load paths, render. No event loop."""

from __future__ import annotations

import os

import pytest

pytest.importorskip("PySide6")

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from makercam.io import parse_svg  # noqa: E402


SVG = '<svg width="72" height="72"><rect x="0" y="0" width="72" height="72"/></svg>'


def test_main_window_loads_and_renders(qapp_guard):
    from makercam.app.main import MainWindow

    window = MainWindow()
    paths = parse_svg(SVG)
    window.load_paths(paths)

    assert window._paths == paths
    assert len(window.canvas._source_items) == len(paths)

    from makercam.cam.params import CutParams
    from makercam.cam import profile

    cut = profile(paths, CutParams(tooldiameter=0.25))
    window.canvas.set_toolpath(cut)
    assert len(window.canvas._toolpath_items) > 0


@pytest.fixture
def qapp_guard():
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    yield app
