"""Tool library editor dialog (new feature; model in :mod:`makercam.toolbase`)."""

from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLineEdit,
    QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit, QPushButton, QSpinBox,
    QVBoxLayout, QWidget,
)

from ..toolbase import Tool, ToolLibrary, tool_from_params
from . import icons
from .widgets import length_spin, percent_spin, rate_spin


class ToolLibraryDialog(QDialog):
    """Edits a working copy of the library; OK writes it back and saves."""

    def __init__(self, library: ToolLibrary, doc_unit: str = "mm", toolpaths=None,
                 parent=None):
        super().__init__(parent)
        self.setWindowTitle("Tool library")
        self.setMinimumSize(720, 460)
        self.library = library
        self.doc_unit = doc_unit
        self.toolpaths = list(toolpaths or [])
        self.tools: list[Tool] = [replace(t) for t in library.tools]
        self._loading = False
        self._current: Tool | None = None

        outer = QVBoxLayout(self)
        body = QHBoxLayout()
        outer.addLayout(body, 1)

        # left: list + buttons
        left = QVBoxLayout()
        self.list = QListWidget()
        self.list.currentRowChanged.connect(self._on_row)
        left.addWidget(self.list, 1)
        row = QHBoxLayout()
        self.buttons_ = {}
        for key, icon, tip, fn in (("add", "plus", "Add tool", self.add_tool),
                                   ("duplicate", "duplicate", "Duplicate", self.duplicate_tool),
                                   ("delete", "trash", "Delete", self.delete_tool),
                                   ("up", "up", "Move up", lambda: self.move_tool(-1)),
                                   ("down", "down", "Move down", lambda: self.move_tool(1))):
            b = QPushButton()
            b.setIcon(icons.icon(icon))
            b.setToolTip(tip)
            b.clicked.connect(fn)
            row.addWidget(b)
            self.buttons_[key] = b
        left.addLayout(row)
        self.import_button = QPushButton("Import from toolpath")
        self.import_button.setIcon(icons.icon("import"))
        self.import_button.clicked.connect(self.import_from_toolpath)
        self.import_button.setEnabled(bool(self.toolpaths))
        left.addWidget(self.import_button)
        body.addLayout(left, 2)

        # right: form
        self.form_widget = QWidget()
        form = QFormLayout(self.form_widget)
        self.name = QLineEdit()
        self.kind = QComboBox()
        self.kind.setEditable(True)
        self.kind.addItems(["end mill", "ball nose", "v-bit", "drill", "engraver", "other"])
        self.unit = QComboBox()
        self.unit.addItems(["in", "mm"])
        self.flutes = QSpinBox()
        self.flutes.setRange(1, 12)
        self.diameter = length_spin("mm", 0.0, 0.0001, 1000)
        self.feed = rate_spin("mm")
        self.plunge = rate_spin("mm")
        self.stepover = percent_spin(40, 1, 100, 1)
        self.stepdown = length_spin("mm", 0.0, 0.0001, 1000)
        self.safety = length_spin("mm", 0.0, -1000, 1000)
        self.notes = QPlainTextEdit()
        self.notes.setFixedHeight(60)
        form.addRow("Name", self.name)
        form.addRow("Type", self.kind)
        form.addRow("Unit", self.unit)
        form.addRow("Diameter", self.diameter)
        form.addRow("Flutes", self.flutes)
        form.addRow("Feed rate", self.feed)
        form.addRow("Plunge rate", self.plunge)
        form.addRow("Overlap (stepover)", self.stepover)
        form.addRow("Single pass depth", self.stepdown)
        form.addRow("Safety height", self.safety)
        form.addRow("Notes", self.notes)
        body.addWidget(self.form_widget, 3)

        self.name.textEdited.connect(self._commit)
        self.kind.currentTextChanged.connect(self._commit)
        self.flutes.valueChanged.connect(self._commit)
        for w in (self.diameter, self.feed, self.plunge, self.stepover, self.stepdown,
                  self.safety):
            w.valueChanged.connect(self._commit)
        self.notes.textChanged.connect(self._commit)
        self.unit.activated.connect(self._on_unit_changed)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        outer.addWidget(bb)

        self._reload_list()

    # -- list handling ---------------------------------------------------------
    def _label(self, t: Tool) -> str:
        return f"{t.name}   Ø {t.diameter:.4g} {t.unit}   · {t.kind}"

    def _reload_list(self, select: int = 0) -> None:
        self._loading = True
        self.list.clear()
        for t in self.tools:
            self.list.addItem(QListWidgetItem(self._label(t)))
        self._loading = False
        if self.tools:
            self.list.setCurrentRow(max(0, min(select, len(self.tools) - 1)))
        else:
            self._on_row(-1)

    def _on_row(self, row: int) -> None:
        if self._loading:
            return
        self._current = self.tools[row] if 0 <= row < len(self.tools) else None
        self.form_widget.setEnabled(self._current is not None)
        for k in ("duplicate", "delete", "up", "down"):
            self.buttons_[k].setEnabled(self._current is not None)
        if self._current is not None:
            self._load_form(self._current)

    def _set_form_unit(self, unit: str) -> None:
        for w, kind in ((self.diameter, "len"), (self.stepdown, "len"), (self.safety, "len"),
                        (self.feed, "rate"), (self.plunge, "rate")):
            w.setSuffix(f" {unit}" if kind == "len" else f" {unit}/min")
            w.setDecimals(5 if (unit == "in" and kind == "len") else (3 if kind == "len" else 2))

    def _load_form(self, t: Tool) -> None:
        self._loading = True
        self._set_form_unit(t.unit)
        self.name.setText(t.name)
        self.kind.setCurrentText(t.kind)
        self.unit.setCurrentText(t.unit)
        self.flutes.setValue(t.flutes)
        self.diameter.setValue(t.diameter)
        self.feed.setValue(t.feedrate)
        self.plunge.setValue(t.plungerate)
        self.stepover.setValue(t.stepover * 100)
        self.stepdown.setValue(t.stepdown)
        self.safety.setValue(t.safetyheight)
        self.notes.setPlainText(t.notes)
        self._loading = False

    def _commit(self, *_) -> None:
        if self._loading or self._current is None:
            return
        t = self._current
        t.name = self.name.text()
        t.kind = self.kind.currentText()
        t.flutes = self.flutes.value()
        t.diameter = self.diameter.value()
        t.feedrate = self.feed.value()
        t.plungerate = self.plunge.value()
        t.stepover = self.stepover.value() / 100.0
        t.stepdown = self.stepdown.value()
        t.safetyheight = self.safety.value()
        t.notes = self.notes.toPlainText()
        item = self.list.currentItem()
        if item is not None:
            item.setText(self._label(t))

    def _on_unit_changed(self, *_) -> None:
        """Switch the tool's unit, converting all values."""
        if self._current is None:
            return
        new_unit = self.unit.currentText()
        if new_unit == self._current.unit:
            return
        self._commit()
        conv = self._current.converted(new_unit)
        idx = self.tools.index(self._current)
        self.tools[idx] = conv
        self._current = conv
        self._load_form(conv)
        self.list.item(idx).setText(self._label(conv))

    # -- actions ---------------------------------------------------------------------
    def add_tool(self) -> Tool:
        t = Tool(name="New tool", diameter=3.0 if self.doc_unit == "mm" else 0.125,
                 unit=self.doc_unit)
        if self.doc_unit == "in":
            t.feedrate, t.plungerate, t.stepdown, t.safetyheight = 30, 10, 0.03125, 0.125
        self.tools.append(t)
        self._reload_list(len(self.tools) - 1)
        return t

    def duplicate_tool(self) -> None:
        if self._current is None:
            return
        import uuid
        i = self.tools.index(self._current)
        c = replace(self._current, id=uuid.uuid4().hex[:12], name=self._current.name + " (copy)")
        self.tools.insert(i + 1, c)
        self._reload_list(i + 1)

    def delete_tool(self) -> None:
        if self._current is None:
            return
        i = self.tools.index(self._current)
        del self.tools[i]
        self._reload_list(i)

    def move_tool(self, delta: int) -> None:
        if self._current is None:
            return
        i = self.tools.index(self._current)
        j = max(0, min(len(self.tools) - 1, i + delta))
        if i != j:
            self.tools.insert(j, self.tools.pop(i))
            self._reload_list(j)

    def import_from_toolpath(self, tp=None) -> Tool | None:
        if tp is None:
            tp = next((t for t in self.toolpaths if t.active), None) or \
                (self.toolpaths[0] if self.toolpaths else None)
        if tp is None:
            return None
        t = tool_from_params(tp.params, self.doc_unit, f"{tp.name} tool")
        self.tools.append(t)
        self._reload_list(len(self.tools) - 1)
        return t

    def accept(self) -> None:
        self._commit()
        self.library.tools = [replace(t) for t in self.tools]
        try:
            self.library.save()
        except OSError as exc:
            QMessageBox.warning(self, "Tool library", f"Could not save the tool library: {exc}")
            return
        super().accept()
