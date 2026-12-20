"""CAM parameter dialogs: one per operation, showing only that op's AS3 fields
(in AS3 order, see Main.as ``menuSelect``), plus the tool-library combo.
"""

from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QWidget,
    QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QInputDialog,
    QLabel, QLineEdit, QMessageBox, QPushButton, QVBoxLayout,
)

from ..cam.params import CutParams
from ..toolbase import Tool, ToolLibrary, apply_tool, tool_from_params
from ..units import convert_params, conversion_factor
from .widgets import length_spin, percent_spin, rate_spin

OPS = ("profile", "pocket", "follow", "drill")
OP_TITLES = {"profile": "Profile", "pocket": "Pocket", "follow": "Follow path",
             "drill": "Drill"}

# (field key, label, widget kind) in AS3 order.
OP_FIELDS: dict[str, list[tuple[str, str, str]]] = {
    "profile": [("tooldiameter", "Tool diameter", "length"),
                ("targetdepth", "Target depth", "length"),
                ("outside", "Inside / outside", "outside"),
                ("safetyheight", "Safety height", "length"),
                ("stocksurface", "Stock surface", "length"),
                ("stepdown", "Step down", "length"),
                ("feedrate", "Feed rate", "rate"),
                ("plungerate", "Plunge rate", "rate"),
                ("dir", "Direction", "dir")],
    "pocket": [("tooldiameter", "Tool diameter", "length"),
               ("targetdepth", "Target depth", "length"),
               ("safetyheight", "Safety height", "length"),
               ("stocksurface", "Stock surface", "length"),
               ("stepover", "Step over", "percent"),
               ("stepdown", "Step down", "length"),
               ("roughingclearance", "Roughing clearance", "length"),
               ("feedrate", "Feed rate", "rate"),
               ("plungerate", "Plunge rate", "rate"),
               ("dir", "Direction", "dir")],
    "follow": [("tooldiameter", "Tool diameter", "length"),
               ("targetdepth", "Target depth", "length"),
               ("safetyheight", "Safety height", "length"),
               ("stocksurface", "Stock surface", "length"),
               ("stepdown", "Step down", "length"),
               ("feedrate", "Feed rate", "rate"),
               ("plungerate", "Plunge rate", "rate")],
    "drill": [("tooldiameter", "Tool diameter", "length"),
              ("targetdepth", "Target depth", "length"),
              ("center", "Drill location", "center"),
              ("spacing", "Hole spacing", "length"),
              ("safetyheight", "Safety height", "length"),
              ("stocksurface", "Stock surface", "length"),
              ("stepdown", "Peck distance", "length"),
              ("plungerate", "Plunge rate", "rate")],
}
# fields that a library tool provides
TOOL_FIELDS = ("tooldiameter", "feedrate", "plungerate", "stepover", "stepdown",
               "safetyheight")


def default_params(op: str, unit: str, name: str = "") -> CutParams:
    """AS3 dialog defaults (Main.as menuSelect) in ``unit``."""
    inch = unit == "in"
    tool = 0.125 if inch else 5.0
    return CutParams(
        safetyheight=0.125 if inch else 15.0,
        stocksurface=0.0,
        targetdepth=-0.76 if inch else -10.0,
        stepdown=0.03125 if inch else 1.5,
        stepover=0.4,
        feedrate=30.0 if inch else 1500.0,
        plungerate=10.0 if inch else 800.0,
        tooldiameter=tool,
        roughingclearance=0.0,
        outside=True,
        center=True,
        spacing=tool * 2,
        dir=1,
        name=name or op,
    )


def rescale_params(params: CutParams, from_unit: str, to_unit: str) -> CutParams:
    return convert_params(params, conversion_factor(from_unit, to_unit))


def _item_index(combo: QComboBox, data) -> int:
    for i in range(combo.count()):
        if combo.itemData(i) == data:
            return i
    return -1


class CutParamsDialog(QDialog):
    """Create/edit dialog for one CAM operation."""

    def __init__(self, op: str, params: CutParams | None = None, unit: str = "in",
                 parent=None, library: ToolLibrary | None = None, editing: bool = False,
                 default_name: str = ""):
        super().__init__(parent)
        self.op = op
        self.unit = unit
        self.library = library
        self.editing = editing
        self._loading = True
        base = params or default_params(op, unit, default_name)
        if default_name and not editing:
            base = replace(base, name=default_name)
        self._base = base
        self.setWindowTitle(f"{'Edit' if editing else 'New'} {OP_TITLES[op].lower()}")
        self.setMinimumWidth(380)

        layout = QVBoxLayout(self)
        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignLeft)
        layout.addLayout(form)

        self.name = QLineEdit(base.name)
        form.addRow("Name", self.name)

        # tool library combo
        self.tool_combo = QComboBox()
        self.tool_combo.setObjectName("toolCombo")
        self.modified_label = QLabel("")
        self.modified_label.setObjectName("hint")
        self.save_tool_button = QPushButton("Save as new tool…")
        self.save_tool_button.clicked.connect(self._on_save_tool_clicked)
        tool_row = QHBoxLayout()
        tool_row.addWidget(self.tool_combo, 1)
        tool_row.addWidget(self.modified_label)
        form.addRow("Tool", tool_row)
        form.addRow("", self.save_tool_button)
        self._fill_tool_combo(base.tool_id)
        self.tool_combo.currentIndexChanged.connect(self._on_tool_selected)

        self.w: dict[str, QWidget] = {}
        for key, label, kind in OP_FIELDS[op]:
            widget = self._make(kind, key)
            self.w[key] = widget
            form.addRow(label, widget)
        if op == "drill":
            self.w["center"].currentIndexChanged.connect(self._sync_spacing_enabled)

        self._set_widgets(base)
        self._sync_spacing_enabled()
        self._loading = False
        self._update_modified()
        for key in TOOL_FIELDS:
            w = self.w.get(key)
            if w is not None and hasattr(w, "valueChanged"):
                w.valueChanged.connect(self._update_modified)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.button_box = buttons

    # -- construction helpers -------------------------------------------------
    def _make(self, kind: str, key: str):
        u = self.unit
        if kind == "length":
            return length_spin(u)
        if kind == "rate":
            return rate_spin(u)
        if kind == "percent":
            return percent_spin(maximum=1000.0)
        combo = QComboBox()
        if kind == "outside":
            combo.addItem("Outside", True)
            combo.addItem("Inside", False)
        elif kind == "dir":
            combo.addItem("Counter clockwise", 1)
            combo.addItem("Clockwise", 2)
        elif kind == "center":
            combo.addItem("Path center", True)
            combo.addItem("Fill pattern", False)
        return combo

    def _fill_tool_combo(self, select_id) -> None:
        self.tool_combo.blockSignals(True)
        self.tool_combo.clear()
        self.tool_combo.addItem("Custom", None)
        if self.library is not None:
            for t in self.library:
                self.tool_combo.addItem(t.label(self.unit), t.id)
        idx = _item_index(self.tool_combo, select_id)
        self.tool_combo.setCurrentIndex(max(idx, 0))
        self.tool_combo.blockSignals(False)
        self.save_tool_button.setEnabled(self.library is not None)

    def _set_widgets(self, p: CutParams) -> None:
        was = self._loading
        self._loading = True
        for key, w in self.w.items():
            v = getattr(p, key)
            if key == "stepover":
                w.setValue(v * 100.0)
            elif isinstance(w, QComboBox):
                w.setCurrentIndex(max(_item_index(w, v), 0))
            else:
                w.setValue(float(v))
        self._loading = was

    def _value(self, key: str):
        w = self.w[key]
        if key == "stepover":
            return w.value() / 100.0
        if isinstance(w, QComboBox):
            return w.currentData()
        return w.value()

    # -- tool library behaviour ---------------------------------------------------
    def selected_tool(self) -> Tool | None:
        tid = self.tool_combo.currentData()
        return self.library.get(tid) if (self.library is not None and tid) else None

    def _on_tool_selected(self) -> None:
        tool = self.selected_tool()
        if tool is None:
            self._base = replace(self._base, tool_id=None)
        else:
            self._base = apply_tool(self._current_params(), tool, self.unit)
            self._set_widgets(self._base)
        self._sync_spacing_enabled()
        self._update_modified()

    def is_modified_from_tool(self) -> bool:
        tool = self.selected_tool()
        if tool is None:
            return False
        ref = apply_tool(self._current_params(), tool, self.unit)
        for key in TOOL_FIELDS:
            if key in self.w and abs(self._value(key) - getattr(ref, key)) > 1e-6:
                return True
        return False

    def _update_modified(self, *_):
        if self._loading:
            return
        self.modified_label.setText("• modified" if self.is_modified_from_tool() else "")

    def _sync_spacing_enabled(self, *_):
        if "spacing" in self.w:
            self.w["spacing"].setEnabled(self.w["center"].currentData() is False)

    def save_tool_as(self, name: str) -> Tool | None:
        """Add the current values to the library (and persist it)."""
        if self.library is None or not name:
            return None
        tool = tool_from_params(self._current_params(), self.unit, name)
        self.library.add(tool)
        try:
            self.library.save()
        except OSError as exc:
            QMessageBox.warning(self, "Tool library", f"Could not save the library: {exc}")
        self._fill_tool_combo(tool.id)
        self._base = replace(self._base, tool_id=tool.id)
        self._update_modified()
        return tool

    def _on_save_tool_clicked(self) -> None:
        name, ok = QInputDialog.getText(self, "Save as new tool", "Tool name:",
                                        text=f"Ø{self._value('tooldiameter'):.4g} {self.unit}")
        if ok and name.strip():
            self.save_tool_as(name.strip())

    # -- result -------------------------------------------------------------------
    def _current_params(self) -> CutParams:
        updates = {key: self._value(key) for key in self.w}
        updates["name"] = self.name.text().strip() or self.op
        updates["tool_id"] = self.tool_combo.currentData()
        return replace(self._base, **updates)

    def params(self) -> CutParams:
        p = self._current_params()
        if self.op == "drill" and p.center:
            p = replace(p, spacing=self._base.spacing)
        return p
