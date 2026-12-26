"""Auxiliary dialogs: transforms, shapes, preferences, tabs, batch edit,
G-code export, nesting (with a worker thread) and background image.
"""

from __future__ import annotations

import os

from PySide6.QtCore import QThread, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
    QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QProgressBar, QPushButton, QToolButton, QVBoxLayout, QWidget,
)

from .. import __authors__, __copyright__, __version__
from ..defaults import default
from .widgets import (int_spin, length_spin, number_spin, percent_spin, rate_spin)

OK_CANCEL = QDialogButtonBox.Ok | QDialogButtonBox.Cancel


class FormDialog(QDialog):
    """Title + form + OK/Cancel. Subclasses add rows via :meth:`row`."""

    def __init__(self, title: str, parent=None, ok_text: str | None = None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(340)
        self.root = QVBoxLayout(self)
        self.form = QFormLayout()
        self.form.setLabelAlignment(Qt.AlignLeft)
        self.root.addLayout(self.form)
        self.buttons = QDialogButtonBox(OK_CANCEL)
        if ok_text:
            self.buttons.button(QDialogButtonBox.Ok).setText(ok_text)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self.root.addWidget(self.buttons)

    def row(self, label: str, widget: QWidget):
        self.form.addRow(label, widget)
        return widget

    def hint(self, text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setObjectName("hint")
        lbl.setWordWrap(True)
        self.form.addRow(lbl)
        return lbl


# -- transforms ---------------------------------------------------------------
class ScaleDialog(FormDialog):
    def __init__(self, parent=None):
        super().__init__("Scale selection", parent)
        self.x = self.row("Scale X", percent_spin(100.0, 0.001, 100000.0, 2))
        self.y = self.row("Scale Y", percent_spin(100.0, 0.001, 100000.0, 2))
        self.lock = self.row("", QCheckBox("Lock aspect ratio"))
        self.lock.setChecked(True)
        self.x.valueChanged.connect(lambda v: self.lock.isChecked() and self.y.setValue(v))
        self.y.valueChanged.connect(lambda v: self.lock.isChecked() and self.x.setValue(v))

    def factors(self) -> tuple[float, float]:
        return self.x.value() / 100.0, self.y.value() / 100.0


class RotateDialog(FormDialog):
    def __init__(self, parent=None):
        super().__init__("Rotate selection", parent)
        self.angle = self.row("Rotate", number_spin(0.0, -3600, 3600, 3, " °"))

    def degrees(self) -> float:
        return self.angle.value()


class SkewDialog(FormDialog):
    def __init__(self, parent=None):
        super().__init__("Skew selection", parent)
        self.x = self.row("Skew X", percent_spin(0.0, -1000, 1000, 2))
        self.y = self.row("Skew Y", percent_spin(0.0, -1000, 1000, 2))

    def factors(self) -> tuple[float, float]:
        return self.x.value() / 100.0, self.y.value() / 100.0


# -- insert shapes (AS3 fields + defaults) ----------------------------------------
SHAPE_KINDS = ("circle", "ellipse", "rectangle", "rounded_rectangle", "polygon", "star")
SHAPE_TITLES = {"circle": "Circle", "ellipse": "Ellipse", "rectangle": "Rectangle",
                "rounded_rectangle": "Rounded rectangle", "polygon": "Polygon",
                "star": "Star"}


class ShapeDialog(FormDialog):
    def __init__(self, kind: str, unit: str, parent=None):
        super().__init__(f"Insert {SHAPE_TITLES[kind].lower()}", parent)
        self.kind = kind
        self.unit = unit
        def L(name: str = "shape_size"):
            return length_spin(unit, default(name, unit), 0.0001, 100000.0)

        self.f: dict[str, QWidget] = {}
        if kind == "circle":
            self.f["diameter"] = self.row("Diameter", L())
        elif kind == "ellipse":
            self.f["width"] = self.row("Ellipse width", L())
            self.f["height"] = self.row("Ellipse height", L())
        elif kind == "rectangle":
            self.f["width"] = self.row("Rectangle width", L())
            self.f["height"] = self.row("Rectangle height", L())
        elif kind == "rounded_rectangle":
            self.f["width"] = self.row("Rectangle width", L())
            self.f["height"] = self.row("Rectangle height", L())
            self.f["radius"] = self.row("Corner radius", L("corner_radius"))
        elif kind == "polygon":
            self.f["sides"] = self.row("Number of sides", int_spin(6, 3, 1000))
            self.f["radius"] = self.row("Radius", L())
        elif kind == "star":
            self.f["points"] = self.row("Number of points", int_spin(6, 3, 1000))
            self.f["radius"] = self.row("Radius", L())
            self.f["pointiness"] = self.row("Pointiness", percent_spin(50.0, 0.0, 99.0, 1))

    def values(self) -> dict:
        return {k: w.value() for k, w in self.f.items()}

    def make_path(self, center):
        from ..geometry import shapes
        v = self.values()
        k = self.kind
        if k == "circle":
            return shapes.circle(v["diameter"], center)
        if k == "ellipse":
            return shapes.ellipse(v["width"], v["height"], center)
        corner = (center[0] - v.get("width", 0) / 2, center[1] - v.get("height", 0) / 2)
        if k == "rectangle":
            return shapes.rectangle(v["width"], v["height"], corner)
        if k == "rounded_rectangle":
            return shapes.rounded_rectangle(v["width"], v["height"], v["radius"], corner)
        if k == "polygon":
            return shapes.polygon(int(v["sides"]), v["radius"], center)
        return shapes.star(int(v["points"]), v["radius"], v["pointiness"], center)


# -- preferences -----------------------------------------------------------------
class PreferencesDialog(FormDialog):
    def __init__(self, doc, parent=None):
        super().__init__("Preferences", parent)
        p, unit = doc.prefs, doc.unit
        self.dpi = self.row("SVG import resolution", number_spin(p.import_dpi, 1, 2400, 2, " px/in"))
        self.hint("Inkscape 0.92+ and web/CSS: 96 (default)\n"
                  "Illustrator: 72  ·  Inkscape 0.91 and older: 90")
        self.snap_local = self.row("", QCheckBox("Snap to local points"))
        self.snap_local.setChecked(p.snap_local)
        self.snap_grid = self.row("", QCheckBox("Snap to grid"))
        self.snap_grid.setChecked(p.snap_to_grid)
        self.precision = self.row("Output precision", int_spin(p.precision or 0, 0, 8, " decimals"))
        self.precision.setSpecialValueText("Default for unit")
        self.tolerance = self.row(f"Machining tolerance", length_spin(unit, p.tolerance or 0.0, 0.0, 10.0))
        self.tolerance.setSpecialValueText("Default for unit")
        self.nest_bitmap = self.row("Nesting bitmap size", int_spin(p.nest_bitmap_size, 20, 4000, " px"))
        self.separate = self.row("", QCheckBox("Separate toolpaths by boundary"))
        self.separate.setChecked(p.separate_toolpaths)
        self.arc_fitting = self.row("", QCheckBox("Arc fitting (emit G2/G3 arcs)"))
        self.arc_fitting.setChecked(p.arc_fitting)

    def apply_to(self, prefs) -> bool:
        """Write values into ``prefs``; returns True if toolpaths need recalculating."""
        regen = (bool(prefs.tolerance) != bool(self.tolerance.value())
                 or (self.tolerance.value() and abs(prefs.tolerance - self.tolerance.value()) > 1e-12)
                 or prefs.arc_fitting != self.arc_fitting.isChecked())
        prefs.import_dpi = self.dpi.value()
        prefs.snap_local = self.snap_local.isChecked()
        prefs.snap_to_grid = self.snap_grid.isChecked()
        prefs.precision = self.precision.value() or None
        prefs.tolerance = self.tolerance.value() or None
        prefs.nest_bitmap_size = self.nest_bitmap.value()
        prefs.separate_toolpaths = self.separate.isChecked()
        prefs.arc_fitting = self.arc_fitting.isChecked()
        return bool(regen)


# -- about -------------------------------------------------------------------------
class AboutDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("About SnakeKAM")
        authors = "<br>".join(
            f"<b>{name}</b> — {what}" + (f'<br><a href="mailto:{mail}">{mail}</a>' if mail else "")
            for name, mail, what in __authors__)
        self.text = QLabel(
            f"<h2>SnakeKAM {__version__}</h2>"
            "<p>Turns vector drawings into G-code for CNC routers.</p>"
            f"<p>{authors}</p>"
            '<p>A Python port of <a href="https://github.com/shapeoko/makercam">MakerCAM</a>, '
            'derived from <a href="https://github.com/Jack000/PartKAM">PartKAM</a> '
            "(Copyright (C) Jack Qiao).</p>"
            f"<p>{__copyright__}<br>Free software under the "
            '<a href="https://www.gnu.org/licenses/lgpl-3.0.html">GNU LGPL, version 3</a>, '
            "without any warranty.</p>")
        self.text.setTextFormat(Qt.RichText)
        self.text.setWordWrap(True)
        self.text.setOpenExternalLinks(True)
        self.text.setMinimumWidth(400)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 12, 20, 16)
        layout.addWidget(self.text)
        layout.addWidget(buttons)


# -- tabs --------------------------------------------------------------------------
class TabsDialog(FormDialog):
    def __init__(self, unit: str, parent=None):
        super().__init__("Add tabs", parent)
        def length(name: str):
            return length_spin(unit, default(name, unit), 0.0001, 100000)

        self.spacing = self.row("Tab spacing", length("tab_spacing"))
        self.width = self.row("Tab width", length("tab_width"))
        self.height = self.row("Tab height", length("tab_height"))
        self.hint("Width is the material left standing; the tool diameter is added "
                  "automatically. Each outline gets at least two tabs if they fit.")

    def values(self) -> tuple[float, float, float]:
        return self.spacing.value(), self.width.value(), self.height.value()


# -- batch edit ---------------------------------------------------------------------
BATCH_FIELDS = [  # key, label, kind
    ("tooldiameter", "Tool diameter", "length"),
    ("targetdepth", "Target depth", "length"),
    ("outside", "Inside / outside", "outside"),
    ("safetyheight", "Safety height", "length"),
    ("stocksurface", "Stock surface", "length"),
    ("stepover", "Step over", "percent"),
    ("stepdown", "Step down", "length"),
    ("roughingclearance", "Roughing clearance", "length"),
    ("feedrate", "Feed rate", "rate"),
    ("plungerate", "Plunge rate", "rate"),
    ("dir", "Direction", "dir"),
    ("center", "Drill location", "center"),
    ("spacing", "Hole spacing", "length"),
]


class BatchDialog(FormDialog):
    """Only fields whose checkbox is ticked are applied."""

    def __init__(self, defaults, parent=None):
        unit = defaults.unit
        super().__init__("Batch edit selected toolpaths", parent)
        self.setMinimumWidth(420)
        self.hint("Tick the fields to change; unticked fields are left as they are.")
        self.checks: dict[str, QCheckBox] = {}
        self.widgets: dict[str, QWidget] = {}
        for key, label, kind in BATCH_FIELDS:
            if kind == "length":
                w = length_spin(unit)
            elif kind == "rate":
                w = rate_spin(unit)
            elif kind == "percent":
                w = percent_spin()
            else:
                w = QComboBox()
                items = {"outside": [("Outside", True), ("Inside", False)],
                         "dir": [("Counter clockwise", 1), ("Clockwise", 2)],
                         "center": [("Path center", True), ("Fill pattern", False)]}[kind]
                for text, data in items:
                    w.addItem(text, data)
            v = getattr(defaults, key)
            if key == "stepover":
                w.setValue(v * 100)
            elif isinstance(w, QComboBox):
                for i in range(w.count()):
                    if w.itemData(i) == v:
                        w.setCurrentIndex(i)
            else:
                w.setValue(v)
            cb = QCheckBox(label)
            w.setEnabled(False)
            cb.toggled.connect(w.setEnabled)
            self.checks[key] = cb
            self.widgets[key] = w
            self.form.addRow(cb, w)

    def changes(self) -> dict:
        out = {}
        for key, cb in self.checks.items():
            if not cb.isChecked():
                continue
            w = self.widgets[key]
            if key == "stepover":
                out[key] = w.value() / 100.0
            elif isinstance(w, QComboBox):
                out[key] = w.currentData()
            else:
                out[key] = w.value()
        return out


# -- export G-code ------------------------------------------------------------------
class ExportGcodeDialog(QDialog):
    def __init__(self, doc, parent=None):
        super().__init__(parent)
        self.doc = doc
        self.setWindowTitle("Export G-code")
        self.setMinimumSize(380, 340)
        lay = QVBoxLayout(self)
        lbl = QLabel("Calculated toolpaths to export")
        lbl.setObjectName("sectionTitle")
        lay.addWidget(lbl)
        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.NoSelection)
        any_active = any(tp.active for tp in doc.toolpaths if self._ok(tp))
        for tp in doc.toolpaths:
            if not self._ok(tp):
                continue
            item = QListWidgetItem(f"{tp.name}  —  Ø {tp.params.tooldiameter:.4g} {doc.unit}")
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if (tp.active or not any_active) else Qt.Unchecked)
            item.setData(Qt.UserRole, tp)
            self.list.addItem(item)
        lay.addWidget(self.list, 1)
        row = QHBoxLayout()
        row.addWidget(QLabel("Postprocessor"))
        self.post = QComboBox()
        self.post.addItem("Standard G-Code", 0)
        row.addWidget(self.post, 1)
        lay.addLayout(row)
        self.preview = QLabel("")
        self.preview.setObjectName("hint")
        lay.addWidget(self.preview)
        self.buttons = QDialogButtonBox(OK_CANCEL)
        self.buttons.button(QDialogButtonBox.Ok).setText("Save…")
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        lay.addWidget(self.buttons)
        self.list.itemChanged.connect(self._update_preview)
        self._update_preview()

    @staticmethod
    def _ok(tp) -> bool:
        return tp.result is not None and tp.result.processed

    def selected_toolpaths(self) -> list:
        out = []
        for i in range(self.list.count()):
            it = self.list.item(i)
            if it.checkState() == Qt.Checked:
                out.append(it.data(Qt.UserRole))
        return out

    def gcode(self) -> str | None:
        return self.doc.to_gcode(self.selected_toolpaths())

    def _update_preview(self, *_):
        tps = self.selected_toolpaths()
        g = self.doc.to_gcode(tps) if tps else None
        n = len(g.splitlines()) if g else 0
        self.preview.setText(f"{n} lines of G-code from {len(tps)} toolpath(s)")
        self.buttons.button(QDialogButtonBox.Ok).setEnabled(bool(tps))


# -- nesting ------------------------------------------------------------------------
class NestDialog(FormDialog):
    def __init__(self, unit: str, parent=None):
        super().__init__("Start nesting", parent, ok_text="Start")
        self.angles = self.row("Angles", int_spin(4, 1, 360))
        self.gap = self.row("Space between objects", length_spin(unit, 0.0, 0.0, 1000.0))
        self.group_overlap = self.row("", QCheckBox("Group overlapping toolpaths"))
        self.group_overlap.setChecked(True)
        self.group_profiles = self.row("", QCheckBox("Group profile operations"))

    def options(self) -> dict:
        return dict(angles=self.angles.value(), gap=self.gap.value(),
                    group_overlapping=self.group_overlap.isChecked(),
                    group_profiles=self.group_profiles.isChecked())


class NestWorker(QThread):
    """Runs the read-only :func:`nest_document` off the GUI thread."""

    progressed = Signal(float)
    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(self, doc, options: dict, parent=None):
        super().__init__(parent)
        self.doc = doc
        self.options = options
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def run(self) -> None:
        from ..nest import nest_document
        try:
            res = nest_document(self.doc, progress=self.progressed.emit,
                                cancelled=lambda: self._cancel, **self.options)
        except Exception as exc:  # noqa: BLE001 - report everything to the user
            self.failed.emit(str(exc))
            return
        self.succeeded.emit(res)


class NestProgressDialog(QDialog):
    def __init__(self, doc, options: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Nesting")
        self.setMinimumWidth(340)
        self.setModal(True)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Arranging parts on the material…"))
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        lay.addWidget(self.bar)
        self.cancel_button = QPushButton("Cancel")
        lay.addWidget(self.cancel_button, 0, Qt.AlignRight)
        self.result = None
        self.error: str | None = None
        self.worker = NestWorker(doc, options, self)
        self.worker.progressed.connect(lambda f: self.bar.setValue(int(f * 1000)))
        self.worker.succeeded.connect(self._done)
        self.worker.failed.connect(self._failed)
        self.cancel_button.clicked.connect(self._cancel)

    def start(self) -> None:
        self.worker.start()

    def _cancel(self) -> None:
        self.cancel_button.setEnabled(False)
        self.cancel_button.setText("Stopping…")
        self.worker.cancel()

    def _done(self, res) -> None:
        self.result = res
        self.accept()

    def _failed(self, msg: str) -> None:
        self.error = msg
        self.reject()

    def done(self, code) -> None:  # make sure the thread is gone before closing
        if self.worker.isRunning():
            self.worker.cancel()
            self.worker.wait(5000)
        super().done(code)

    def exec_nest(self):
        self.start()
        self.exec()
        return self.result


# -- background image -----------------------------------------------------------------
class BackgroundDialog(FormDialog):
    def __init__(self, unit: str, current: dict | None, parent=None):
        super().__init__("Background image", parent)
        self.unit = unit
        self.remove_requested = False
        row = QHBoxLayout()
        self.file = QLineEdit(current["filename"] if current and "filename" in current else "")
        browse = QToolButton()
        browse.setText("…")
        browse.clicked.connect(self._browse)
        row.addWidget(self.file, 1)
        row.addWidget(browse)
        self.form.addRow("Image file", row)
        default_ppu = 96.0 if unit == "in" else 96.0 / 25.4
        ppu = current.get("px_per_unit", default_ppu) if current else default_ppu
        op = current.get("opacity", 0.5) if current else 0.5
        self.ppu = self.row("Image resolution", number_spin(ppu, 0.001, 100000, 3, f" px/{unit}"))
        self.opacity = self.row("Visibility", percent_spin(op * 100.0, 0.0, 100.0, 0))
        remove = QPushButton("Remove image")
        remove.clicked.connect(self._remove)
        self.root.insertWidget(1, remove)

    def _browse(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Background image", "",
                                           "Images (*.png *.jpg *.jpeg *.bmp *.gif *.svg)")
        if f:
            self.file.setText(f)

    def _remove(self) -> None:
        self.remove_requested = True
        self.accept()

    def values(self):
        """(filename|None, px_per_unit, opacity 0..1)"""
        fn = None if self.remove_requested else (self.file.text().strip() or None)
        return fn, self.ppu.value(), self.opacity.value() / 100.0


def file_name_of(path: str | None) -> str:
    return os.path.basename(path) if path else "Untitled"
