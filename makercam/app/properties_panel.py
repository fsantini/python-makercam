"""Properties dock: selection geometry (X/Y/W/H) or document info + quick prefs."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox, QDockWidget, QFormLayout, QFrame, QHBoxLayout, QLabel, QStackedWidget,
    QToolButton, QVBoxLayout, QWidget,
)

from . import icons
from .widgets import length_spin

QUICK_PREFS = (("snap_local", "Snap to local points"),
               ("snap_to_grid", "Snap to grid"),
               ("arc_fitting", "Arc fitting (G2/G3)"),
               ("separate_toolpaths", "Separate toolpaths by boundary"))


class PropertiesPanel(QDockWidget):
    positionEdited = Signal(float, float)     # new min-corner X, Y
    sizeEdited = Signal(float, float)         # new W, H
    prefToggled = Signal(str, bool)

    def __init__(self, parent=None):
        super().__init__("Properties", parent)
        self.setObjectName("propertiesDock")
        self.setAllowedAreas(Qt.LeftDockWidgetArea | Qt.RightDockWidgetArea)
        self.stack = QStackedWidget()
        self.setWidget(self.stack)
        self._unit = "in"
        self._bounds = None
        self._updating = False

        # page 0: selection
        sel = QWidget()
        v = QVBoxLayout(sel)
        v.setContentsMargins(12, 10, 12, 10)
        self.count_label = QLabel("")
        self.count_label.setObjectName("heading")
        self.kind_label = QLabel("")
        self.kind_label.setObjectName("hint")
        v.addWidget(self.count_label)
        v.addWidget(self.kind_label)
        form = QFormLayout()
        self.x = length_spin("in", 0, -1e6, 1e6)
        self.y = length_spin("in", 0, -1e6, 1e6)
        self.w = length_spin("in", 0, 0, 1e6)
        self.h = length_spin("in", 0, 0, 1e6)
        form.addRow("X", self.x)
        form.addRow("Y", self.y)
        lock_row = QHBoxLayout()
        lock_row.addWidget(self.w, 1)
        self.lock = QToolButton()
        self.lock.setCheckable(True)
        self.lock.setChecked(True)
        self.lock.setToolTip("Lock aspect ratio")
        lock_row.addWidget(self.lock)
        form.addRow("W", lock_row)
        form.addRow("H", self.h)
        v.addLayout(form)
        v.addStretch(1)
        self.stack.addWidget(sel)
        for box in (self.x, self.y):
            box.editingFinished.connect(self._emit_position)
        for box in (self.w, self.h):
            box.editingFinished.connect(lambda b=box: self._emit_size(b))

        # page 1: document
        docp = QWidget()
        d = QVBoxLayout(docp)
        d.setContentsMargins(12, 10, 12, 10)
        title = QLabel("Document")
        title.setObjectName("heading")
        d.addWidget(title)
        self.doc_info = QLabel("")
        self.doc_info.setObjectName("hint")
        d.addWidget(self.doc_info)
        sec = QLabel("QUICK PREFERENCES")
        sec.setObjectName("sectionTitle")
        d.addSpacing(10)
        d.addWidget(sec)
        self.pref_boxes: dict[str, QCheckBox] = {}
        for key, label in QUICK_PREFS:
            cb = QCheckBox(label)
            cb.toggled.connect(lambda on, k=key: (not self._updating) and self.prefToggled.emit(k, on))
            d.addWidget(cb)
            self.pref_boxes[key] = cb
        d.addStretch(1)
        self.stack.addWidget(docp)
        self.refresh_icons()

    def refresh_icons(self) -> None:
        self.lock.setIcon(icons.icon("width"))

    def _set_unit(self, unit: str) -> None:
        if unit != self._unit:
            self._unit = unit
            for b in (self.x, self.y, self.w, self.h):
                b.setSuffix(f" {unit}")
                b.setDecimals(5 if unit == "in" else 3)

    def update_from(self, doc) -> None:
        """Refresh from the document (selection or document page)."""
        self._updating = True
        try:
            self._set_unit(doc.unit)
            ids = doc.selected_ids()
            if ids:
                b = doc.bounds(ids)
                self._bounds = b
                closed = sum(1 for i in ids if doc.is_closed(i))
                self.count_label.setText(f"{len(ids)} path{'s' if len(ids) != 1 else ''} selected")
                self.kind_label.setText(f"{closed} closed, {len(ids) - closed} open")
                if b is not None:
                    self.x.setValue(b[0])
                    self.y.setValue(b[1])
                    self.w.setValue(b[2] - b[0])
                    self.h.setValue(b[3] - b[1])
                self.stack.setCurrentIndex(0)
            else:
                self._bounds = None
                b = doc.bounds()
                size = f"{b[2] - b[0]:.4g} × {b[3] - b[1]:.4g} {doc.unit}" if b else "empty"
                self.doc_info.setText(
                    f"Unit: {doc.unit}\nPaths: {len(doc.path_ids())}\n"
                    f"Toolpaths: {len(doc.toolpaths)}\nExtent: {size}")
                for key, cb in self.pref_boxes.items():
                    cb.setChecked(bool(getattr(doc.prefs, key)))
                self.stack.setCurrentIndex(1)
        finally:
            self._updating = False

    def _emit_position(self) -> None:
        if self._updating or self._bounds is None:
            return
        if abs(self.x.value() - self._bounds[0]) > 1e-9 or abs(self.y.value() - self._bounds[1]) > 1e-9:
            self.positionEdited.emit(self.x.value(), self.y.value())

    def _emit_size(self, box) -> None:
        if self._updating or self._bounds is None:
            return
        ow = self._bounds[2] - self._bounds[0]
        oh = self._bounds[3] - self._bounds[1]
        w, h = self.w.value(), self.h.value()
        if abs(w - ow) < 1e-9 and abs(h - oh) < 1e-9:
            return
        if self.lock.isChecked():
            if box is self.w and ow > 1e-12:
                h = oh * w / ow
            elif box is self.h and oh > 1e-12:
                w = ow * h / oh
        self.sizeEdited.emit(w, h)
