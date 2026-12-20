"""Toolbars that wrap instead of hiding buttons.

``QToolBar`` hides buttons that do not fit behind a tiny extension button.
:class:`WrapToolBar` is still a ``QToolBar`` (so it docks, styles and saves
state like one), but it holds a single container whose :class:`FlowLayout`
wraps its buttons onto extra rows (horizontal bar) or extra columns (vertical
bar) and grows the toolbar to fit, so every command stays visible.
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (QFrame, QLayout, QSizePolicy, QToolBar, QToolButton,
                               QWidget, QWidgetItem)


class _Stretch(QWidget):
    """Marker: items after it are pushed to the end of their row when they fit."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(0, 0)


class FlowLayout(QLayout):
    """Lays widgets out in lines along ``orientation`` and wraps to new lines.

    ``Qt.Horizontal``: rows that wrap by width (height follows width).
    ``Qt.Vertical``: columns that wrap by height (width follows height).
    A :class:`_Stretch` item right-aligns the items after it on the last
    line when they fit there; otherwise they wrap as usual.
    """

    def __init__(self, orientation=Qt.Horizontal, spacing: int = 2, line_spacing: int = 2):
        super().__init__()
        self._items: list = []
        self.orientation = orientation
        self._spacing = spacing
        self._line_spacing = line_spacing
        self.setContentsMargins(0, 0, 0, 0)

    # -- QLayout plumbing ------------------------------------------------------
    def addItem(self, item) -> None:  # noqa: N802
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, i):  # noqa: N802
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i):  # noqa: N802
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):  # noqa: N802
        return Qt.Orientations()

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return self.orientation == Qt.Horizontal

    def heightForWidth(self, width: int) -> int:  # noqa: N802
        return self._do_layout(QRect(0, 0, width, 0), apply=False)

    def extent_for(self, length: int) -> int:
        """Thickness needed for the given length (height for width, or width for height)."""
        if self.orientation == Qt.Horizontal:
            return self._do_layout(QRect(0, 0, length, 0), apply=False)
        return self._do_layout(QRect(0, 0, 0, length), apply=False)

    def setGeometry(self, rect: QRect) -> None:  # noqa: N802
        super().setGeometry(rect)
        self._do_layout(rect, apply=True)

    def sizeHint(self) -> QSize:  # noqa: N802
        return self.minimumSize()

    def minimumSize(self) -> QSize:  # noqa: N802
        """Big enough for the largest single item (so nothing ever overflows)."""
        size = QSize(0, 0)
        for it in self._visible():
            size = size.expandedTo(it.sizeHint())
        m = self.contentsMargins()
        return size + QSize(m.left() + m.right(), m.top() + m.bottom())

    # -- layout ------------------------------------------------------------------
    def _visible(self):
        return [it for it in self._items
                if it.widget() is None or not it.widget().isHidden()]

    def _do_layout(self, rect: QRect, apply: bool) -> int:
        horiz = self.orientation == Qt.Horizontal
        m = self.contentsMargins()
        r = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        # main = direction items flow in; cross = direction lines stack in
        main_len = r.width() if horiz else r.height()
        items = self._visible()

        def main_of(s: QSize) -> int:
            return s.width() if horiz else s.height()

        def cross_of(s: QSize) -> int:
            return s.height() if horiz else s.width()

        lines: list[list] = [[]]
        used = 0
        stretch_at: dict[int, int] = {}   # line index -> position of stretch in that line
        for idx, it in enumerate(items):
            w = it.widget()
            if isinstance(w, _Stretch):
                rest = items[idx + 1:]
                rest_len = sum(main_of(x.sizeHint()) for x in rest) + self._spacing * max(0, len(rest) - 1)
                if lines[-1] and used + self._spacing + rest_len > main_len:
                    lines.append([])       # tail doesn't fit: wrap it
                    used = 0
                stretch_at[len(lines) - 1] = len(lines[-1])
                continue
            hint = it.sizeHint()
            need = main_of(hint) + (self._spacing if lines[-1] else 0)
            if lines[-1] and used + need > main_len:
                lines.append([])
                used = 0
                need = main_of(hint)
            lines[-1].append(it)
            used += need

        cross_pos = r.top() if horiz else r.left()
        total = 0
        for li, line in enumerate(lines):
            if not line:
                continue
            thick = max(cross_of(it.sizeHint()) for it in line)
            line_len = sum(main_of(it.sizeHint()) for it in line) + self._spacing * (len(line) - 1)
            gap_at = stretch_at.get(li)
            extra = max(0, main_len - line_len) if gap_at is not None else 0
            pos = r.left() if horiz else r.top()
            for k, it in enumerate(line):
                if k == gap_at:
                    pos += extra
                hint = it.sizeHint()
                if apply:
                    off = (thick - cross_of(hint)) // 2     # center within the line
                    if horiz:
                        it.setGeometry(QRect(QPoint(pos, cross_pos + off), hint))
                    else:
                        it.setGeometry(QRect(QPoint(cross_pos + off, pos), hint))
                pos += main_of(hint) + self._spacing
            cross_pos += thick + self._line_spacing
            total += thick + (self._line_spacing if total else 0)
        cross_margin = (m.top() + m.bottom()) if horiz else (m.left() + m.right())
        return total + cross_margin


class _WrapContainer(QWidget):
    """The single widget inside a WrapToolBar; reports the size its flow needs."""

    def __init__(self, orientation, parent=None):
        super().__init__(parent)
        self.flow = FlowLayout(orientation)
        self.setLayout(self.flow)
        if orientation == Qt.Horizontal:
            self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        else:
            self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)
        self._last_extent = -1

    def _extent(self) -> int:
        length = self.width() if self.flow.orientation == Qt.Horizontal else self.height()
        return self.flow.extent_for(max(length, 1))

    def sizeHint(self) -> QSize:  # noqa: N802
        base = self.flow.minimumSize()
        ext = self._extent() if self.isVisible() else 0
        if self.flow.orientation == Qt.Horizontal:
            return QSize(base.width(), max(base.height(), ext))
        return QSize(max(base.width(), ext), base.height())

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return self.sizeHint()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        ext = self._extent()
        if ext != self._last_extent:
            # the number of lines changed: let the toolbar / main window regrow
            self._last_extent = ext
            self.updateGeometry()
            tb = self.parentWidget()
            if tb is not None:
                tb.updateGeometry()


class WrapToolBar(QToolBar):
    """A non-movable QToolBar whose buttons wrap instead of overflowing."""

    def __init__(self, title: str, parent=None, orientation=Qt.Horizontal):
        super().__init__(title, parent)
        self.setMovable(False)
        self.setFloatable(False)
        self.setOrientation(orientation)
        self._container = _WrapContainer(orientation, self)
        self.addWidget(self._container)
        self._bar_actions: list[QAction] = []

    # -- building ----------------------------------------------------------------
    def add_action(self, action: QAction) -> QToolButton:
        b = QToolButton(self._container)
        b.setDefaultAction(action)
        b.setAutoRaise(True)
        b.setIconSize(self.iconSize())
        b.setToolButtonStyle(Qt.ToolButtonIconOnly)
        self._container.flow.addWidget(b)
        self._bar_actions.append(action)
        return b

    def add_widget(self, widget: QWidget) -> QWidget:
        widget.setParent(self._container)
        if isinstance(widget, QToolButton):
            widget.setIconSize(self.iconSize())
            if widget.defaultAction() is not None:
                self._bar_actions.append(widget.defaultAction())
        self._container.flow.addWidget(widget)
        return widget

    def add_separator(self) -> None:
        sep = QFrame(self._container)
        horiz = self.orientation() == Qt.Horizontal
        sep.setObjectName("barSeparatorH" if horiz else "barSeparatorV")
        if horiz:
            sep.setFixedSize(9, 24)
        else:
            sep.setFixedSize(24, 9)
        self._container.flow.addWidget(sep)

    def add_stretch(self) -> None:
        """Push the following items to the end of the line when they fit."""
        self._container.flow.addWidget(_Stretch(self._container))

    def bar_actions(self) -> list[QAction]:
        """Actions of the buttons in this bar, in order."""
        return list(self._bar_actions)

    def buttons(self) -> list[QToolButton]:
        return self._container.findChildren(QToolButton)
