"""Application theme: palette, stylesheet and canvas colors.

One :class:`Theme` holds every color the UI uses — widget chrome *and* the
canvas (paths, toolpaths, grid, selection) — so the canvas renderer and the
widgets always agree.  ``apply(app, name)`` installs Fusion + a QPalette + the
stylesheet; ``current()`` returns the active theme for code that paints.

Design: a dark graphite "workshop" UI with a warm amber accent (the colour of
a CNC spindle LED) and a teal for toolpaths; a matching light variant.
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication


@dataclass(frozen=True)
class Theme:
    name: str
    # chrome
    window: str
    panel: str
    surface: str          # inputs, lists
    surface_alt: str      # hover rows, raised buttons
    border: str
    text: str
    text_dim: str
    text_disabled: str
    icon: str
    accent: str
    accent_hover: str
    accent_soft: str      # translucent accent fill for checked/selected
    accent_text_on_soft: str
    on_accent: str
    danger: str
    # canvas
    canvas_bg: str
    grid_minor: str
    grid_major: str
    axis_x: str
    axis_y: str
    path: str
    path_open: str
    path_selected: str
    path_hover: str
    node: str
    node_fill: str
    handle: str
    toolpath: str
    toolpath_width: str   # with alpha
    toolpath_highlight: str
    drill: str
    tab: str
    boundary: str
    rubberband: str
    rubberband_fill: str
    sim_cut: str
    sim_travel: str


DARK = Theme(
    name="dark",
    window="#15171c", panel="#1b1e24", surface="#22262e", surface_alt="#2a2f38",
    border="#2f343e", text="#e6e8ec", text_dim="#9aa1ad", text_disabled="#5c6370",
    icon="#b8bec9", accent="#ffad33", accent_hover="#ffc061",
    accent_soft="rgba(255,173,51,0.16)", accent_text_on_soft="#ffbf5e",
    on_accent="#1a1205", danger="#ff6b6b",
    canvas_bg="#101216", grid_minor="#191c22", grid_major="#232831",
    axis_x="#7a3b3b", axis_y="#3b6b45",
    path="#d5dbe6", path_open="#9fb4d6", path_selected="#ffad33", path_hover="#ffffff",
    node="#ffad33", node_fill="#101216", handle="#5fb3ff",
    toolpath="#2ed3b7", toolpath_width="#2ed3b730", toolpath_highlight="#ff7ac8",
    drill="#ff6b6b", tab="#5fb3ff", boundary="#b48cff",
    rubberband="#ffad33", rubberband_fill="#ffad3322",
    sim_cut="#ff5d5d", sim_travel="#6f8fd8",
)

LIGHT = Theme(
    name="light",
    window="#eef0f3", panel="#f7f8fa", surface="#ffffff", surface_alt="#eceef2",
    border="#d5d9e0", text="#1d2128", text_dim="#5d6573", text_disabled="#a8aeb8",
    icon="#4a515d", accent="#e08600", accent_hover="#f59a12",
    accent_soft="rgba(224,134,0,0.14)", accent_text_on_soft="#b86e00",
    on_accent="#ffffff", danger="#d64545",
    canvas_bg="#fbfbfc", grid_minor="#eff1f4", grid_major="#dfe3e9",
    axis_x="#e3a3a3", axis_y="#9ccda7",
    path="#27303d", path_open="#4b6da3", path_selected="#e08600", path_hover="#000000",
    node="#e08600", node_fill="#ffffff", handle="#2a7de1",
    toolpath="#0f9e86", toolpath_width="#0f9e8630", toolpath_highlight="#d6338f",
    drill="#d64545", tab="#2a7de1", boundary="#7b4fd6",
    rubberband="#e08600", rubberband_fill="#e0860022",
    sim_cut="#d63a3a", sim_travel="#5872c4",
)

THEMES = {"dark": DARK, "light": LIGHT}
_current: Theme = DARK


def current() -> Theme:
    return _current


def qcolor(spec: str) -> QColor:
    """Parse ``#rrggbb``, ``#rrggbbaa`` (CSS order!) or ``rgba(...)`` into QColor."""
    s = spec.strip()
    if s.startswith("#") and len(s) == 9:
        c = QColor(s[:7])
        c.setAlpha(int(s[7:9], 16))
        return c
    if s.startswith("rgba"):
        r, g, b, a = [x.strip() for x in s[s.index("(") + 1:s.index(")")].split(",")]
        c = QColor(int(r), int(g), int(b))
        c.setAlphaF(float(a))
        return c
    return QColor(s)


def stylesheet(t: Theme) -> str:
    return f"""
* {{ outline: 0; }}
QWidget {{ color: {t.text}; font-size: 10pt; }}
QMainWindow, QDialog {{ background: {t.window}; }}
QMainWindow::separator {{ background: {t.window}; width: 4px; height: 4px; }}
QToolTip {{ background: {t.surface_alt}; color: {t.text}; border: 1px solid {t.border};
           padding: 5px 8px; border-radius: 6px; }}

/* menus */
QMenuBar {{ background: {t.window}; padding: 2px 6px; }}
QMenuBar::item {{ background: transparent; padding: 5px 10px; border-radius: 6px; }}
QMenuBar::item:selected {{ background: {t.surface_alt}; }}
QMenu {{ background: {t.panel}; border: 1px solid {t.border}; border-radius: 8px; padding: 6px; }}
QMenu::item {{ padding: 6px 28px 6px 12px; border-radius: 5px; }}
QMenu::item:selected {{ background: {t.accent_soft}; color: {t.accent_text_on_soft}; }}
QMenu::item:disabled {{ color: {t.text_disabled}; }}
QMenu::separator {{ height: 1px; background: {t.border}; margin: 5px 8px; }}
QMenu::icon {{ padding-left: 8px; }}

/* toolbars */
QToolBar {{ background: {t.window}; border: none; padding: 4px; spacing: 2px; }}
QToolBar::separator {{ background: {t.border}; width: 1px; height: 1px; margin: 6px 6px; }}
QToolBar#toolPalette {{ background: {t.panel}; border-right: 1px solid {t.border}; padding: 8px 6px; spacing: 4px; }}
QFrame#barSeparatorH {{ background: {t.border}; margin: 2px 4px; border: none; }}
QFrame#barSeparatorV {{ background: {t.border}; margin: 4px 2px; border: none; }}
QToolButton {{ background: transparent; border: 1px solid transparent; border-radius: 7px; padding: 5px; }}
QToolButton:hover {{ background: {t.surface_alt}; }}
QToolButton:pressed {{ background: {t.border}; }}
QToolButton:checked {{ background: {t.accent_soft}; border: 1px solid {t.accent}; }}
QToolButton[popupMode="1"] {{ padding-right: 14px; }}
QToolButton::menu-indicator {{ image: none; }}
QToolButton#primary {{ background: {t.accent}; color: {t.on_accent}; font-weight: 600; padding: 5px 12px; }}
QToolButton#primary:hover {{ background: {t.accent_hover}; }}

/* docks */
QDockWidget {{ titlebar-close-icon: none; color: {t.text_dim}; }}
QDockWidget::title {{ background: {t.panel}; padding: 8px 10px; text-align: left;
                      border-bottom: 1px solid {t.border}; font-weight: 600; }}
QDockWidget > QWidget {{ background: {t.panel}; }}

/* inputs */
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QPlainTextEdit, QTextEdit {{
    background: {t.surface}; border: 1px solid {t.border}; border-radius: 6px;
    padding: 4px 8px; selection-background-color: {t.accent}; selection-color: {t.on_accent}; }}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus, QPlainTextEdit:focus {{
    border: 1px solid {t.accent}; }}
QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QComboBox:disabled {{
    color: {t.text_disabled}; background: {t.panel}; }}
QSpinBox::up-button, QDoubleSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::down-button {{
    width: 0; border: none; }}
QComboBox::drop-down {{ border: none; width: 18px; }}
QComboBox QAbstractItemView {{ background: {t.panel}; border: 1px solid {t.border};
    selection-background-color: {t.accent_soft}; selection-color: {t.text}; padding: 4px; }}

/* buttons */
QPushButton {{ background: {t.surface_alt}; border: 1px solid {t.border}; border-radius: 6px;
              padding: 6px 14px; }}
QPushButton:hover {{ border-color: {t.text_dim}; }}
QPushButton:pressed {{ background: {t.border}; }}
QPushButton:disabled {{ color: {t.text_disabled}; }}
QPushButton:default, QPushButton#primary {{ background: {t.accent}; color: {t.on_accent};
              border: 1px solid {t.accent}; font-weight: 600; }}
QPushButton:default:hover, QPushButton#primary:hover {{ background: {t.accent_hover}; }}
QPushButton#danger {{ color: {t.danger}; }}

QCheckBox, QRadioButton {{ spacing: 8px; }}
QCheckBox::indicator, QRadioButton::indicator {{ width: 16px; height: 16px; }}
QCheckBox::indicator {{ border: 1px solid {t.text_dim}; border-radius: 4px; background: {t.surface}; }}
QCheckBox::indicator:checked {{ background: {t.accent}; border-color: {t.accent}; }}
QRadioButton::indicator {{ border: 1px solid {t.text_dim}; border-radius: 8px; background: {t.surface}; }}
QRadioButton::indicator:checked {{ background: {t.accent}; border: 4px solid {t.surface}; }}

QSlider::groove:horizontal {{ height: 4px; background: {t.border}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {t.accent}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: {t.text}; width: 14px; height: 14px; margin: -5px 0;
                              border-radius: 7px; }}
QProgressBar {{ background: {t.surface}; border: 1px solid {t.border}; border-radius: 6px;
               text-align: center; height: 14px; }}
QProgressBar::chunk {{ background: {t.accent}; border-radius: 5px; }}

/* lists / trees */
QListView, QTreeView, QTableView, QListWidget, QTreeWidget {{
    background: {t.panel}; border: none; alternate-background-color: {t.surface}; }}
QListView::item, QTreeView::item {{ padding: 5px 4px; border-radius: 5px; }}
QListView::item:hover, QTreeView::item:hover {{ background: {t.surface_alt}; }}
QListView::item:selected, QTreeView::item:selected {{ background: {t.accent_soft}; color: {t.text}; }}
QHeaderView::section {{ background: {t.panel}; color: {t.text_dim}; border: none;
                        border-bottom: 1px solid {t.border}; padding: 5px; }}

QGroupBox {{ border: 1px solid {t.border}; border-radius: 8px; margin-top: 14px; padding: 10px 8px 8px 8px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 4px; color: {t.text_dim}; }}
QTabWidget::pane {{ border: 1px solid {t.border}; border-radius: 8px; top: -1px; }}
QTabBar::tab {{ background: transparent; padding: 6px 12px; color: {t.text_dim}; border-bottom: 2px solid transparent; }}
QTabBar::tab:selected {{ color: {t.text}; border-bottom: 2px solid {t.accent}; }}

QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle {{ background: {t.border}; border-radius: 4px; min-height: 24px; min-width: 24px; }}
QScrollBar::handle:hover {{ background: {t.text_disabled}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

QStatusBar {{ background: {t.panel}; border-top: 1px solid {t.border}; color: {t.text_dim}; }}
QStatusBar::item {{ border: none; }}
QStatusBar QLabel {{ color: {t.text_dim}; padding: 0 8px; }}

QLabel#hint {{ color: {t.text_dim}; }}
QLabel#heading {{ font-size: 12pt; font-weight: 600; }}
QLabel#sectionTitle {{ color: {t.text_dim}; font-size: 8.5pt; font-weight: 600; letter-spacing: 1px; }}
QFrame#card {{ background: {t.surface}; border: 1px solid {t.border}; border-radius: 8px; }}
QGraphicsView {{ border: none; }}
"""


def apply(app: QApplication | None = None, name: str = "dark") -> Theme:
    """Install theme ``name`` on ``app`` (default: the running QApplication)."""
    global _current
    _current = THEMES.get(name, DARK)
    t = _current
    app = app or QApplication.instance()
    if app is None:
        return t
    app.setStyle("Fusion")
    pal = QPalette()
    roles = {
        QPalette.Window: t.window, QPalette.WindowText: t.text, QPalette.Base: t.surface,
        QPalette.AlternateBase: t.panel, QPalette.ToolTipBase: t.surface_alt,
        QPalette.ToolTipText: t.text, QPalette.Text: t.text, QPalette.Button: t.surface_alt,
        QPalette.ButtonText: t.text, QPalette.BrightText: t.danger, QPalette.Highlight: t.accent,
        QPalette.HighlightedText: t.on_accent, QPalette.Link: t.accent,
        QPalette.PlaceholderText: t.text_disabled, QPalette.Mid: t.border, QPalette.Dark: t.window,
    }
    for role, col in roles.items():
        pal.setColor(role, qcolor(col))
    for role in (QPalette.Text, QPalette.WindowText, QPalette.ButtonText):
        pal.setColor(QPalette.Disabled, role, qcolor(t.text_disabled))
    app.setPalette(pal)
    font = QFont(app.font())
    for family in ("Inter", "Cantarell", "Noto Sans", "Segoe UI", "SF Pro Text", "Helvetica Neue"):
        if family in _families():
            font.setFamily(family)
            break
    font.setPointSizeF(10)
    app.setFont(font)
    app.setStyleSheet(stylesheet(t))
    from . import icons
    icons._icon.cache_clear()
    return t


def _families() -> set[str]:
    from PySide6.QtGui import QFontDatabase
    return set(QFontDatabase.families())
