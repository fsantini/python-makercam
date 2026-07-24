"""Main window: SVG viewer + CAM invoker + G-code exporter.

The window owns a single :class:`~makercam.document.Document` and drives all
path/toolpath/unit state through it (CONTRACTS §5b) — no parallel copies of
paths or cuts are kept in the widgets. The canvas is a dumb renderer that
reports selection changes back via a Qt signal; this window is the only place
that talks to both the ``Document`` and the ``MakerCamCanvas``.
"""

from __future__ import annotations

import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QActionGroup
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFileDialog, QLabel, QMainWindow, QMessageBox,
    QToolBar,
)

from ..document import Document
from ..cam.params import CutParams
from ..units import convert_params, conversion_factor
from ..postprocess.simulate import parse_moves
from .canvas import MakerCamCanvas
from .params_dialog import CutParamsDialog
from .simulation import Simulation
from .simulation_panel import SimulationPanel
from .toolpath_panel import ToolpathPanel

_OPS = ("profile", "pocket", "follow", "drill")
_DPI_CHOICES = ("72", "96", "150", "300")


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("MakerCAM")
        self.resize(1000, 750)

        self.doc = Document(unit="in", import_dpi=96.0)
        self._last_params: dict[str, CutParams] = {}

        self.canvas = MakerCamCanvas(self)
        self.setCentralWidget(self.canvas)
        self.canvas.selectionChanged.connect(self._on_canvas_selection_changed)

        self.toolpath_panel = ToolpathPanel(self)
        self.addDockWidget(Qt.RightDockWidgetArea, self.toolpath_panel)
        self.toolpath_panel.visibilityChanged.connect(self._on_toolpath_visibility_changed)
        self.toolpath_panel.deleteRequested.connect(self._on_toolpath_delete_requested)
        self.toolpath_panel.editRequested.connect(self._on_toolpath_edit_requested)
        self.toolpath_panel.selectionChanged.connect(self._on_toolpath_selection_changed)

        self.simulation_panel = SimulationPanel(self)
        self.addDockWidget(Qt.BottomDockWidgetArea, self.simulation_panel)
        self.simulation_panel.distanceChanged.connect(self._on_sim_distance_changed)
        self.simulation_panel.hide()
        self._simulation: Simulation | None = None

        self._build_menu()
        self._build_toolbar()
        self._build_statusbar()

        self._refresh_grid()
        self._update_unit_label()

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

        cut_width_action = QAction("Show cut &width", self, checkable=True)
        cut_width_action.setChecked(True)
        cut_width_action.triggered.connect(self.canvas.set_show_cut_width)
        view_menu.addAction(cut_width_action)

        simulate_action = QAction("&Simulate", self)
        simulate_action.triggered.connect(self.simulate)
        view_menu.addAction(simulate_action)

        self.unit_menu_actions = {}
        unit_group = QActionGroup(self)
        unit_group.setExclusive(True)
        for unit in ("in", "mm"):
            action = QAction(f"Units: {unit}", self, checkable=True)
            action.triggered.connect(lambda checked, u=unit: self.set_unit(u))
            unit_group.addAction(action)
            view_menu.addAction(action)
            self.unit_menu_actions[unit] = action
        self.unit_menu_actions[self.doc.unit].setChecked(True)

    def _build_toolbar(self) -> None:
        toolbar = QToolBar("CAM", self)
        self.addToolBar(toolbar)

        self.op_combo = QComboBox()
        self.op_combo.addItems(list(_OPS))
        toolbar.addWidget(self.op_combo)

        generate_action = QAction("Generate", self)
        generate_action.triggered.connect(self.generate)
        toolbar.addAction(generate_action)

        toolbar.addSeparator()

        toolbar.addWidget(QLabel("Import DPI:"))
        self.dpi_combo = QComboBox()
        self.dpi_combo.setEditable(True)
        self.dpi_combo.addItems(_DPI_CHOICES)
        self.dpi_combo.setCurrentText(str(int(self.doc.import_dpi)))
        self.dpi_combo.currentTextChanged.connect(self._on_dpi_changed)
        toolbar.addWidget(self.dpi_combo)

        toolbar.addSeparator()

        toolbar.addWidget(QLabel("Unit:"))
        self.unit_combo = QComboBox()
        self.unit_combo.addItems(["in", "mm"])
        self.unit_combo.setCurrentText(self.doc.unit)
        self.unit_combo.currentTextChanged.connect(self.set_unit)
        toolbar.addWidget(self.unit_combo)

    def _build_statusbar(self) -> None:
        self.unit_label = QLabel()
        self.statusBar().addPermanentWidget(self.unit_label)

    # -- Document <-> canvas sync ------------------------------------------------
    def refresh_canvas(self) -> None:
        """Re-render the canvas from the Document (paths + all toolpaths)."""
        self.canvas.set_source_paths(self.doc.items())
        self.refresh_toolpaths()
        self.canvas.set_selection(self.doc.selected_ids())

    def refresh_toolpaths(self) -> None:
        """Re-render toolpaths on the canvas and refresh the toolpath dock.

        Call this (instead of poking the canvas/panel directly) whenever
        ``doc.toolpaths`` changes: generate, edit, delete, or visibility toggle.
        This drops any running/loaded simulation, since it may no longer
        match the (now stale) toolpaths.
        """
        self.canvas.set_toolpaths(self.doc.toolpaths)
        self.toolpath_panel.set_toolpaths(self.doc.toolpaths)
        self._simulation = None
        self.simulation_panel.set_simulation(None)
        self.canvas.clear_simulation()

    def _refresh_grid(self) -> None:
        self.canvas.set_grid_step(self.doc.unit_profile.grid)

    def _update_unit_label(self) -> None:
        self.unit_label.setText(f"Unit: {self.doc.unit}")
        self.statusBar().showMessage(f"Active unit: {self.doc.unit}", 3000)
        if hasattr(self, "unit_combo"):
            self.unit_combo.blockSignals(True)
            self.unit_combo.setCurrentText(self.doc.unit)
            self.unit_combo.blockSignals(False)
        if hasattr(self, "unit_menu_actions"):
            for unit, action in self.unit_menu_actions.items():
                action.setChecked(unit == self.doc.unit)

    def _on_canvas_selection_changed(self, pids: list) -> None:
        self.doc.set_selection(pids)

    def _on_dpi_changed(self, text: str) -> None:
        try:
            self.doc.import_dpi = float(text)
        except ValueError:
            pass

    # -- actions ---------------------------------------------------------------
    def open_svg(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Open SVG", "", "SVG files (*.svg)")
        if not path:
            return
        try:
            self.doc.load_svg(path)
        except OSError as exc:
            QMessageBox.critical(self, "Open SVG", f"Could not read '{path}': {exc}")
            return
        self.refresh_canvas()
        self.canvas.fit_view()

    def load_paths(self, paths) -> None:
        """Load geometry Paths straight into the Document (used by tests too)."""
        self.doc.add_svg_paths(paths)
        self.refresh_canvas()
        self.canvas.fit_view()

    def _default_params(self, op_name: str) -> CutParams:
        """Dialog defaults for a new toolpath, in the document's current unit.

        Remembered per-op params are already kept in the active unit (converted
        on unit switch); the first-time fallback (`CutParams()` is inch-scale)
        is converted so a fresh toolpath in mm mode starts with mm-sized values
        (e.g. a 3.175 mm tool, not 0.125 mm).
        """
        remembered = self._last_params.get(op_name)
        if remembered is not None:
            return remembered
        base = CutParams()
        if self.doc.unit != "in":
            base = convert_params(base, conversion_factor("in", self.doc.unit))
        return base

    def generate(self) -> None:
        if not self.doc.path_ids():
            QMessageBox.warning(self, "Generate", "Open an SVG file first.")
            return

        op_name = self.op_combo.currentText()
        default_params = self._default_params(op_name)
        dialog = CutParamsDialog(op_name, default_params, unit=self.doc.unit, parent=self)
        if dialog.exec() != CutParamsDialog.Accepted:
            return

        params = dialog.params()
        self._last_params[op_name] = params

        if self.doc.selected_ids():
            self.doc.generate_for_selection(op_name, params)
        else:
            self.doc.generate(op_name, params, self.doc.path_ids())

        self.refresh_toolpaths()

    # -- toolpath panel handlers -------------------------------------------------
    def _on_toolpath_visibility_changed(self, tp, visible: bool) -> None:
        self.doc.set_visible(tp, visible)
        self.refresh_toolpaths()

    def _on_toolpath_delete_requested(self, tp) -> None:
        self.doc.delete_toolpath(tp)
        if self.canvas._highlighted_tp_id == tp.id:
            self.canvas.set_highlighted_toolpath(None)
        self.refresh_toolpaths()

    def _on_toolpath_edit_requested(self, tp) -> None:
        dialog = CutParamsDialog(tp.op, tp.params, unit=self.doc.unit, parent=self)
        if dialog.exec() != CutParamsDialog.Accepted:
            return
        self.doc.update_toolpath(tp, params=dialog.params())
        self.refresh_toolpaths()

    def _on_toolpath_selection_changed(self, tp) -> None:
        self.canvas.set_highlighted_toolpath(tp.id if tp is not None else None)

    def set_unit(self, new_unit: str) -> None:
        if new_unit == self.doc.unit:
            return
        old_unit = self.doc.unit
        self.doc.set_unit(new_unit)  # converts geometry + existing toolpaths
        # also convert the remembered per-op dialog defaults so the next
        # "Generate" starts from unit-appropriate values (tool size, depths, ...)
        factor = conversion_factor(old_unit, new_unit)
        self._last_params = {op: convert_params(p, factor)
                             for op, p in self._last_params.items()}
        self._refresh_grid()
        self.refresh_canvas()
        self._update_unit_label()

    # -- simulation --------------------------------------------------------------
    def simulate(self) -> None:
        """Build a movement simulation from the current G-code and show the
        transport dock, reset to the start (CONTRACTS §5c move parser).
        """
        gcode = self.doc.to_gcode()
        if gcode is None:
            self.statusBar().showMessage("No visible toolpaths to simulate", 3000)
            return

        program = parse_moves(gcode)
        self._simulation = Simulation(program)
        self.simulation_panel.set_simulation(self._simulation)
        self.simulation_panel.show()
        self._on_sim_distance_changed(self.simulation_panel.distance())

    def _on_sim_distance_changed(self, distance: float) -> None:
        if self._simulation is None:
            return
        x, y, _z, kind = self._simulation.position_at(distance)
        self.canvas.set_tool_marker(x, y, cutting=(kind != "rapid"))
        self.canvas.set_sim_trail(self._simulation.segments_up_to(distance))

    def export_gcode(self) -> None:
        gcode = self.doc.to_gcode()
        if gcode is None:
            QMessageBox.warning(self, "Export G-code", "Generate a toolpath first.")
            return

        path, _ = QFileDialog.getSaveFileName(self, "Export G-code", "", "G-code (*.gcode *.nc)")
        if not path:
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
