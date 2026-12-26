"""G-code viewer window: 3D view plus playback.

Used two ways: the main window opens it to simulate its document, and
``snakekam-viewer [file]`` (or ``python -m snakekam.app.viewer``) runs it on its
own.  It only knows G-code text, never the Document.
"""

from __future__ import annotations

import os
import sys

from PySide6.QtCore import QSettings, Qt, QTimer
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QApplication, QDoubleSpinBox, QFileDialog, QLabel, QMainWindow, QMessageBox,
    QToolBar, QVBoxLayout, QWidget,
)

from ..defaults import default
from ..postprocess.simulate import parse_moves
from . import icons, theme
from .simulation import Simulation
from .simulation_panel import SimulationPanel
from .view3d import ToolpathView3D

GCODE_FILTER = "G-code (*.gcode *.nc *.ngc *.tap *.cnc *.gc);;All files (*)"


class GcodeViewer(QMainWindow):
    def __init__(self, settings: QSettings | None = None, standalone: bool = False):
        super().__init__()
        self.settings = settings or QSettings("SnakeKAM", "SnakeKAM")
        self.simulation: Simulation | None = None
        self.current_file: str | None = None
        self._gcode: str | None = None
        self._tool_diameters: dict[int, float] = {}
        self._icon_names: dict[QAction, str] = {}
        self.actions: dict[str, QAction] = {}

        self.setAcceptDrops(True)
        self.resize(1000, 720)
        self.view = ToolpathView3D(self)
        self.panel = SimulationPanel(self)
        body = QWidget(self)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.view, 1)
        layout.addWidget(self.panel)
        self.setCentralWidget(body)
        self.panel.distanceChanged.connect(self._on_distance)

        self._build_toolbar(standalone)
        self.info_label = QLabel("", self)
        self.warning_label = QLabel("", self)
        self.statusBar().addWidget(self.info_label)
        self.statusBar().addPermanentWidget(self.warning_label)
        geometry = self.settings.value("viewerGeometry")
        if geometry is not None:
            self.restoreGeometry(geometry)
        self.clear()

    def _build_toolbar(self, standalone: bool) -> None:
        bar = QToolBar("Viewer", self)
        bar.setMovable(False)
        bar.setContextMenuPolicy(Qt.PreventContextMenu)
        bar.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.addToolBar(bar)

        def add(key, text, icon, shortcut, slot, checkable=False):
            a = QAction(text, self)
            if icon:
                self._icon_names[a] = icon
            a.setShortcut(QKeySequence(shortcut))
            a.setToolTip(f"{text.rstrip('…')} ({shortcut})")
            a.setCheckable(checkable)
            (a.toggled if checkable else a.triggered).connect(slot)
            bar.addAction(a)
            self.actions[key] = a
            return a

        add("open", "Open…", "open", "Ctrl+O", lambda: self.open_dialog())
        add("reload", "Reload", "refresh", "F5", lambda: self.reload())
        bar.addSeparator()
        add("fit", "Fit", "fit", "0", lambda: self.view.fit())
        for name, key in (("iso", "I"), ("top", "T"), ("front", "F"), ("right", "R")):
            add(name, name.capitalize(), None, key, lambda _=False, n=name: self.view.set_view(n))
        bar.addSeparator()
        add("rapids", "Rapids", "eye", "M", self.view.set_show_rapids, True).setChecked(True)
        if standalone:
            add("theme", "Theme", "theme", "Ctrl+T", lambda: self._toggle_theme())
        bar.addSeparator()
        bar.addWidget(QLabel(" Tool Ø ", bar))
        self.tool_spin = QDoubleSpinBox(bar)
        self.tool_spin.setDecimals(3)
        self.tool_spin.setRange(0.001, 1000.0)
        self.tool_spin.setToolTip("Diameter of the drawn tool (G-code files don't state it)")
        self.tool_spin.valueChanged.connect(self.view.set_tool_diameter)
        bar.addWidget(self.tool_spin)

        play = QAction("Play / pause", self)
        play.setShortcut(QKeySequence(Qt.Key_Space))
        play.triggered.connect(self.panel.toggle_play)
        self.addAction(play)
        self.actions["play"] = play
        self.refresh_icons()

    # --------------------------------------------------------------- content
    def clear(self, message: str = "Open a G-code file, or drop one here") -> None:
        self._gcode = None
        self.simulation = None
        self.current_file = None
        self.actions["reload"].setEnabled(False)
        self.view.set_simulation(None)
        self.panel.set_simulation(None)
        self.info_label.setText(message)
        self._show_warnings([])
        self.setWindowTitle("G-code viewer — SnakeKAM")

    def show_gcode(self, gcode: str, title: str, tool_diameters: dict[int, float] | None = None,
                   fit: bool = True) -> bool:
        """Show a program, rewound.  ``tool_diameters`` maps T numbers to diameters
        in the program's unit.  Returns False if it contains no moves."""
        # Controllers commonly start in mm; our own output always states its unit.
        program = parse_moves(gcode, default_unit="mm")
        if not program.moves:
            return False
        old_unit = self.simulation.program.unit if self.simulation is not None else None
        self._gcode = gcode
        self._tool_diameters = dict(tool_diameters or {})
        self.current_file = None
        self.actions["reload"].setEnabled(False)
        self.simulation = Simulation(program)
        self.tool_spin.setSuffix(f" {program.unit}")
        self.tool_spin.setSingleStep(0.5 if program.unit == "mm" else 0.0625)
        if program.unit != old_unit:
            self.tool_spin.setValue(default("viewer_tool", program.unit))
        self.tool_spin.setEnabled(not self._tool_diameters)
        self.view.set_simulation(self.simulation, fit=fit)
        self.view.set_tool_diameter(self.tool_spin.value())
        self.panel.set_simulation(self.simulation)

        lo, hi = self.view.extents()
        d = 2 if program.unit == "mm" else 3
        ranges = "   ".join(f"{axis} {a:.{d}f} … {b:.{d}f}" for axis, a, b in zip("XYZ", lo, hi))
        self.info_label.setText(f"Cut area ({program.unit}):  {ranges}   ·   "
                                f"{len(program.moves)} moves")
        self._show_warnings(program.warnings)
        self.setWindowTitle(f"{title} — G-code viewer")
        return True

    def update_gcode(self, gcode: str, title: str, tool_diameters: dict[int, float],
                     fit: bool = False) -> None:
        """Like :meth:`show_gcode`, but keeps playing if nothing changed."""
        if gcode != self._gcode or tool_diameters != self._tool_diameters or fit:
            self.show_gcode(gcode, title, tool_diameters, fit=fit)

    def _show_warnings(self, warnings: list[str]) -> None:
        n = len(warnings)
        self.warning_label.setText("" if not n else f"⚠ {warnings[0]}" if n == 1
                                   else f"⚠ {n} warnings (hover for details)")
        self.warning_label.setToolTip("\n".join(warnings))

    def open_dialog(self) -> None:
        folder = os.path.dirname(self.current_file) if self.current_file else ""
        path, _ = QFileDialog.getOpenFileName(self, "Open G-code", folder, GCODE_FILTER)
        if path:
            self.open_file(path)

    def open_file(self, path: str, fit: bool = True) -> bool:
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                gcode = f.read()
        except OSError as exc:
            QMessageBox.warning(self, "Open G-code", f"Could not open '{path}': {exc}")
            return False
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            shown = self.show_gcode(gcode, os.path.basename(path), fit=fit)
        finally:
            QApplication.restoreOverrideCursor()
        if not shown:
            QMessageBox.warning(self, "Open G-code", f"No tool moves found in '{path}'.")
            return False
        self.current_file = path
        self.actions["reload"].setEnabled(True)
        return True

    def reload(self) -> None:
        if self.current_file:
            self.open_file(self.current_file, fit=False)

    def _on_distance(self, distance: float) -> None:
        self.view.set_distance(distance)
        if self.simulation is None or not self._tool_diameters:
            return
        move = self.simulation.move_at(distance)
        diameter = self._tool_diameters.get(move.tool)
        if diameter is None:    # the approach before the first T word
            diameter = next(iter(self._tool_diameters.values()))
        self.tool_spin.setValue(diameter)

    # ---------------------------------------------------------------- window
    def refresh_icons(self) -> None:
        for action, name in self._icon_names.items():
            action.setIcon(icons.icon(name))
        self.panel.refresh_icons()

    def apply_theme(self) -> None:
        self.refresh_icons()
        self.view.update()

    def _toggle_theme(self) -> None:
        name = "light" if theme.current().name == "dark" else "dark"
        theme.apply(QApplication.instance(), name)
        self.settings.setValue("theme", name)
        self.apply_theme()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        QTimer.singleShot(500, self._check_opengl)

    def _check_opengl(self) -> None:
        if self.isVisible() and (not self.view.isValid() or self.view.gl_error):
            self._show_warnings(["The 3D view needs OpenGL, which is not available here"])

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if any(u.isLocalFile() for u in event.mimeData().urls()):
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # noqa: N802
        for url in event.mimeData().urls():
            if url.isLocalFile():
                event.acceptProposedAction()
                self.open_file(url.toLocalFile())
                return

    def closeEvent(self, event) -> None:  # noqa: N802
        self.panel.play_button.setChecked(False)
        self.settings.setValue("viewerGeometry", self.saveGeometry())
        event.accept()


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)
    if len(argv) > 1 and argv[1] in ("-h", "--help"):
        print("usage: snakekam-viewer [file.gcode]\n\n"
              "Show a G-code file in 3D and play it back in machine time.")
        return 0
    app = QApplication.instance() or QApplication(argv)
    app.setApplicationName("SnakeKAM")
    app.setOrganizationName("SnakeKAM")
    settings = QSettings("SnakeKAM", "SnakeKAM")
    theme.apply(app, str(settings.value("theme", "dark")))
    viewer = GcodeViewer(settings=settings, standalone=True)
    viewer.show()
    if len(argv) > 1:
        QTimer.singleShot(0, lambda: viewer.open_file(argv[1]))
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
