"""Main window: SVG viewer + CAM invoker + G-code exporter (milestone 1)."""

from __future__ import annotations

import sys

from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFileDialog, QMainWindow, QMessageBox, QToolBar,
)

from ..io import load_svg
from ..cam.params import CutParams, GcodeConfig
from ..cam import profile, pocket, follow, drill
from ..postprocess import process
from .canvas import MakerCamCanvas
from .params_dialog import CutParamsDialog

_OPS = {
    "profile": profile,
    "pocket": pocket,
    "follow": follow,
    "drill": drill,
}


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("MakerCAM")
        self.resize(1000, 750)

        self.canvas = MakerCamCanvas(self)
        self.setCentralWidget(self.canvas)

        self._paths = []
        self._last_cut = None
        self._last_params = CutParams()

        self._build_menu()
        self._build_toolbar()

    # -- UI construction ------------------------------------------------------
    def _build_menu(self) -> None:
        menu = self.menuBar()

        file_menu = menu.addMenu("&File")
        open_action = QAction("&Open SVG...", self)
        open_action.triggered.connect(self.open_svg)
        file_menu.addAction(open_action)

        export_action = QAction("&Export G-code...", self)
        export_action.triggered.connect(self.export_gcode)
        file_menu.addAction(export_action)

        view_menu = menu.addMenu("&View")
        fit_action = QAction("&Fit to view", self)
        fit_action.triggered.connect(self.canvas.fit_view)
        view_menu.addAction(fit_action)

    def _build_toolbar(self) -> None:
        toolbar = QToolBar("CAM", self)
        self.addToolBar(toolbar)

        self.op_combo = QComboBox()
        self.op_combo.addItems(list(_OPS))
        toolbar.addWidget(self.op_combo)

        generate_action = QAction("Generate", self)
        generate_action.triggered.connect(self.generate)
        toolbar.addAction(generate_action)

    # -- actions ---------------------------------------------------------------
    def open_svg(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Open SVG", "", "SVG files (*.svg)")
        if not path:
            return
        try:
            paths = load_svg(path)
        except OSError as exc:
            QMessageBox.critical(self, "Open SVG", f"Could not read '{path}': {exc}")
            return
        self.load_paths(paths)

    def load_paths(self, paths) -> None:
        """Load a list of geometry Paths into the canvas (used by tests too)."""
        self._paths = list(paths)
        self._last_cut = None
        self.canvas.set_source_paths(self._paths)
        self.canvas.clear_toolpaths()
        self.canvas.fit_view()

    def generate(self) -> None:
        if not self._paths:
            QMessageBox.warning(self, "Generate", "Open an SVG file first.")
            return

        op_name = self.op_combo.currentText()
        dialog = CutParamsDialog(op_name, self._last_params, self)
        if dialog.exec() != CutParamsDialog.Accepted:
            return

        params = dialog.params()
        self._last_params = params
        op = _OPS[op_name]
        cut = op(self._paths, params)
        self._last_cut = cut
        self.canvas.set_toolpath(cut)

    def export_gcode(self) -> None:
        if self._last_cut is None:
            QMessageBox.warning(self, "Export G-code", "Generate a toolpath first.")
            return

        path, _ = QFileDialog.getSaveFileName(self, "Export G-code", "", "G-code (*.gcode *.nc)")
        if not path:
            return

        gcode = process([self._last_cut], GcodeConfig())
        if gcode is None:
            QMessageBox.critical(self, "Export G-code", "G-code generation failed.")
            return

        with open(path, "w", newline="", encoding="utf-8") as f:
            f.write(gcode)


def main() -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
