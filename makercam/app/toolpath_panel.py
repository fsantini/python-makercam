"""Toolpaths dock: modern list (op icon, name, tool Ø / tool name, depth, eye).

The panel is deliberately dumb about the Document: it shows a list of
Toolpaths and reports user intent through signals; ``MainWindow`` talks to the
Document.
"""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QDockWidget, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
    QMenu, QToolButton, QVBoxLayout, QWidget,
)

from . import icons
from .theme import current


class _Row(QWidget):
    def __init__(self, tp, unit: str, tool_name: str | None, on_toggle):
        super().__init__()
        self.tp = tp
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 4, 4, 4)
        lay.setSpacing(8)
        self.icon_label = QLabel()
        self.icon_label.setFixedSize(24, 24)
        lay.addWidget(self.icon_label)
        col = QVBoxLayout()
        col.setSpacing(0)
        self.title = QLabel(tp.name)
        self.sub = QLabel()
        self.sub.setObjectName("hint")
        col.addWidget(self.title)
        col.addWidget(self.sub)
        lay.addLayout(col, 1)
        self.eye = QToolButton()
        self.eye.setCheckable(True)
        self.eye.setChecked(tp.visible)
        self.eye.setAutoRaise(True)
        self.eye.setToolTip("Show / hide this toolpath")
        self.eye.toggled.connect(on_toggle)
        lay.addWidget(self.eye)
        self.update_content(unit, tool_name)
        self.refresh_icons()

    def update_content(self, unit: str, tool_name: str | None) -> None:
        tp = self.tp
        p = tp.params
        parts = [f"Ø {p.tooldiameter:.4g} {unit}"]
        if tool_name:
            parts.insert(0, tool_name)
        parts.append(f"depth {p.targetdepth:.4g}")
        if tp.result is None or not tp.result.processed:
            parts.append("⚠ not calculated")
        self.sub.setText(" · ".join(parts))
        self.title.setText(tp.name)

    def refresh_icons(self) -> None:
        self.icon_label.setPixmap(icons.icon(self.tp.op).pixmap(QSize(20, 20)))
        self.eye.setIcon(icons.icon("eye" if self.eye.isChecked() else "eye_off"))


class ToolpathPanel(QDockWidget):
    editRequested = Signal(object)
    deleteRequested = Signal(object)
    duplicateRequested = Signal(object)
    moveRequested = Signal(object, int)
    visibilityChanged = Signal(object, bool)
    selectionChanged = Signal(list)       # list of selected Toolpaths

    def __init__(self, parent=None):
        super().__init__("Toolpaths", parent)
        self.setObjectName("toolpathsDock")
        self.setAllowedAreas(Qt.LeftDockWidgetArea | Qt.RightDockWidgetArea)
        container = QWidget(self)
        layout = QVBoxLayout(container)
        layout.setContentsMargins(8, 8, 8, 8)

        self.list = QListWidget(container)
        self.list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.list.setSpacing(2)
        self.list.itemDoubleClicked.connect(lambda it: self.editRequested.emit(it.data(Qt.UserRole)))
        self.list.itemSelectionChanged.connect(self._on_selection_changed)
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._context_menu)
        layout.addWidget(self.list, 1)

        row = QHBoxLayout()
        self.buttons: dict[str, QToolButton] = {}
        for key, icon, tip, fn in (
                ("edit", "edit", "Edit toolpath", lambda: self._emit_first(self.editRequested)),
                ("delete", "trash", "Delete toolpath", self._delete_selected),
                ("up", "up", "Move up", lambda: self._move(-1)),
                ("down", "down", "Move down", lambda: self._move(1))):
            b = QToolButton()
            b.setToolTip(tip)
            b.setProperty("icon_name", icon)
            b.clicked.connect(fn)
            row.addWidget(b)
            self.buttons[key] = b
        self.edit_button = self.buttons["edit"]
        self.delete_button = self.buttons["delete"]
        row.addStretch(1)
        layout.addLayout(row)
        self.empty_hint = QLabel("No toolpaths yet.\nSelect paths and use the CAM menu.")
        self.empty_hint.setObjectName("hint")
        self.empty_hint.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.empty_hint)
        self.setWidget(container)
        self._toolpaths: list = []
        self._updating = False
        self._unit = "in"
        self._library = None
        self.refresh_icons()

    # -- population -------------------------------------------------------------
    def set_toolpaths(self, toolpaths, unit: str | None = None, library=None) -> None:
        if unit:
            self._unit = unit
        if library is not None:
            self._library = library
        selected_ids = {tp.id for tp in self.selected_toolpaths()}
        self._toolpaths = list(toolpaths)
        self._updating = True
        try:
            self.list.clear()
            for tp in self._toolpaths:
                item = QListWidgetItem()
                item.setData(Qt.UserRole, tp)
                item.setSizeHint(QSize(100, 48))
                self.list.addItem(item)
                row = _Row(tp, self._unit, self._tool_name(tp),
                           lambda vis, tp=tp: self._on_toggle(tp, vis))
                self.list.setItemWidget(item, row)
                if tp.id in selected_ids or tp.active:
                    item.setSelected(True)
        finally:
            self._updating = False
        self.empty_hint.setVisible(not self._toolpaths)
        self._update_buttons()

    def _tool_name(self, tp) -> str | None:
        if self._library is not None and tp.params.tool_id:
            t = self._library.get(tp.params.tool_id)
            return t.name if t else None
        return None

    def rows(self) -> list[_Row]:
        return [self.list.itemWidget(self.list.item(i)) for i in range(self.list.count())]

    def refresh_icons(self) -> None:
        for b in self.buttons.values():
            b.setIcon(icons.icon(b.property("icon_name")))
        for r in self.rows():
            r.refresh_icons()

    def selected_toolpaths(self) -> list:
        return [it.data(Qt.UserRole) for it in self.list.selectedItems()]

    def selected_toolpath(self):
        sel = self.selected_toolpaths()
        return sel[0] if sel else None

    def set_selected(self, toolpaths) -> None:
        ids = {tp.id for tp in toolpaths}
        self._updating = True
        for i in range(self.list.count()):
            it = self.list.item(i)
            it.setSelected(it.data(Qt.UserRole).id in ids)
        self._updating = False
        self._update_buttons()

    # -- callbacks ---------------------------------------------------------------
    def _on_toggle(self, tp, visible: bool) -> None:
        if self._updating:
            return
        for r in self.rows():
            if r.tp is tp:
                r.refresh_icons()
        self.visibilityChanged.emit(tp, visible)

    def _on_selection_changed(self) -> None:
        self._update_buttons()
        if self._updating:
            return
        self.selectionChanged.emit(self.selected_toolpaths())

    def _update_buttons(self) -> None:
        n = len(self.selected_toolpaths())
        self.buttons["edit"].setEnabled(n == 1)
        self.buttons["delete"].setEnabled(n >= 1)
        self.buttons["up"].setEnabled(n == 1)
        self.buttons["down"].setEnabled(n == 1)

    def _emit_first(self, sig) -> None:
        tp = self.selected_toolpath()
        if tp is not None:
            sig.emit(tp)

    def _delete_selected(self) -> None:
        for tp in self.selected_toolpaths():
            self.deleteRequested.emit(tp)

    def _move(self, delta: int) -> None:
        tp = self.selected_toolpath()
        if tp is not None:
            self.moveRequested.emit(tp, delta)

    def _context_menu(self, pos) -> None:
        item = self.list.itemAt(pos)
        if item is None:
            return
        if not item.isSelected():
            self.list.clearSelection()
            item.setSelected(True)
        tp = item.data(Qt.UserRole)
        menu = QMenu(self)
        menu.addAction(icons.icon("edit"), "Edit…", lambda: self.editRequested.emit(tp))
        menu.addAction(icons.icon("duplicate"), "Duplicate", lambda: self.duplicateRequested.emit(tp))
        menu.addAction(icons.icon("eye_off" if tp.visible else "eye"),
                       "Hide" if tp.visible else "Show",
                       lambda: self.visibilityChanged.emit(tp, not tp.visible))
        menu.addSeparator()
        menu.addAction(icons.icon("up"), "Move up", lambda: self.moveRequested.emit(tp, -1))
        menu.addAction(icons.icon("down"), "Move down", lambda: self.moveRequested.emit(tp, 1))
        menu.addSeparator()
        menu.addAction(icons.icon("trash"), "Delete", self._delete_selected)
        menu.exec(self.list.viewport().mapToGlobal(pos))
