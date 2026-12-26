"""SnakeKAM main window (the "shell").

Owns the :class:`~snakekam.document.Document`, the canvas, menus/toolbars/docks
and all dialogs.  Every document change goes through the Document API; after a
change the window refreshes the canvas and panels (CONTRACTS §6b).
"""

from __future__ import annotations

import os
import sys
from dataclasses import replace

from PySide6.QtCore import QSettings, QSize, Qt, QTimer
from PySide6.QtGui import QAction, QActionGroup, QIcon, QKeySequence
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QDialog, QFileDialog, QLabel, QMainWindow, QMenu,
    QFrame, QMessageBox, QScrollArea, QSizePolicy, QToolBar, QToolButton, QWidget,
)

from ..cam.params import CutParams, default_params
from ..document import Document
from ..geometry.transform import Affine
from ..io import export_svg, load_project, save_project
from ..io.project import NS as PROJECT_NS
from ..toolbase import ToolLibrary, default_tools
from ..units import conversion_factor, convert_params
from . import icons, theme
from .canvas import SnakeKamCanvas
from .dialogs import (BackgroundDialog, BatchDialog, ExportGcodeDialog, NestDialog,
                      NestProgressDialog, PreferencesDialog, RotateDialog, ScaleDialog,
                      ShapeDialog, SHAPE_KINDS, SHAPE_TITLES, SkewDialog, TabsDialog,
                      file_name_of)
from .params_dialog import CutParamsDialog, OP_TITLES, OPS
from .properties_panel import PropertiesPanel
from .tool_library import ToolLibraryDialog
from .toolpath_panel import ToolpathPanel
from .viewer import GcodeViewer
from .wrapbar import WrapToolBar

MAX_RECENT = 8
FILE_FILTER = "SnakeKAM projects and SVG (*.svg);;All files (*)"
TOOLS = (("select", "Select", "V", "Select and move paths"),
         ("node", "Node", "A", "Edit nodes and handles"),
         ("pen", "Pen", "P", "Draw bezier paths"),
         ("sketch", "Sketch", "S", "Draw freehand paths"),
         ("pan", "Pan", "H", "Pan the view"),
         ("tab", "Tabs", "T", "Add and move holding tabs"))
TOOL_HINTS = {"select": "Select: click or drag a box; drag to move; Shift adds to the selection",
              "node": "Node: drag points and handles; double-click to add/remove",
              "pen": "Pen: click to add points, drag for curves; Enter or double-click to finish",
              "sketch": "Sketch: draw freehand; the stroke is smoothed into beziers",
              "pan": "Pan: drag to move the view (Space-drag or middle-drag in any tool)",
              "tab": "Tabs: click a profile toolpath to add a tab; drag to move, Del to remove"}


class MainWindow(QMainWindow):
    def __init__(self, doc: Document | None = None, library: ToolLibrary | None = None,
                 settings: QSettings | None = None):
        super().__init__()
        self.settings = settings or QSettings("SnakeKAM", "SnakeKAM")
        self.doc = doc or Document(unit="mm", import_dpi=96.0)
        self.current_file: str | None = None
        self._last_params: dict[str, CutParams] = {}
        self._params_unit = self.doc.unit
        self.viewer: GcodeViewer | None = None      # simulation window, made on demand
        self._viewer_refit = False
        self._viewer_timer = QTimer(self)           # coalesces refreshes of one edit
        self._viewer_timer.setSingleShot(True)
        self._viewer_timer.setInterval(100)
        self._viewer_timer.timeout.connect(self._update_viewer)
        self._icon_names: dict[QAction, str] = {}
        self.actions: dict[str, QAction] = {}
        self._theme_name = str(self.settings.value("theme", "dark"))
        self._background: dict | None = None
        self.tool_library = library if library is not None else self._load_library()

        self.setWindowTitle("SnakeKAM")
        self.resize(1360, 860)
        self.setDockNestingEnabled(True)

        self.canvas = SnakeKamCanvas(self.doc, self)
        self.setCentralWidget(self.canvas)

        self.toolpath_panel = ToolpathPanel(self)
        self.properties_panel = PropertiesPanel(self)
        self.addDockWidget(Qt.RightDockWidgetArea, self.toolpath_panel)
        self.addDockWidget(Qt.RightDockWidgetArea, self.properties_panel)
        for dock in (self.toolpath_panel, self.properties_panel):
            self._make_scrollable(dock)

        self._build_actions()
        self._build_menus()
        self._build_toolbars()
        self._build_statusbar()
        self._wire()

        self._restore_settings()
        self._sync_unit_widgets()
        self.refresh_all()
        self.canvas.set_tool("select")

    # ------------------------------------------------------------------ setup
    def _load_library(self) -> ToolLibrary:
        try:
            return ToolLibrary.load()
        except ValueError as exc:
            from ..toolbase import default_path
            lib = ToolLibrary(default_tools(),
                              default_path().with_suffix(".json.new"))
            QMessageBox.warning(
                self, "Tool library",
                f"{exc}\n\nThe file was left untouched. Built-in tools are used for this "
                f"session; changes will be saved to '{lib.path}'.")
            return lib

    def _act(self, key: str, text: str, icon: str | None = None, shortcut=None,
             slot=None, checkable: bool = False, tip: str | None = None) -> QAction:
        a = QAction(text.replace("&", ""), self)
        a.setMenuRole(QAction.NoRole)
        if icon:
            self._icon_names[a] = icon
            a.setIcon(icons.icon(icon))
        shortcuts = [shortcut] if isinstance(shortcut, str) else list(shortcut or [])
        if shortcuts:
            a.setShortcuts([QKeySequence(s) for s in shortcuts])
        base = tip or text.replace("&", "").rstrip("…")
        a.setToolTip(f"{base} ({shortcuts[0]})" if shortcuts else base)
        a.setStatusTip(base)
        a.setCheckable(checkable)
        if slot is not None:
            if checkable:
                a.toggled.connect(slot)
            else:
                a.triggered.connect(lambda _c=False, s=slot: s())
        self.actions[key] = a
        return a

    def _build_actions(self) -> None:
        A = self._act
        # file
        A("new", "New", "new", "Ctrl+N", self.new_document)
        A("open", "Open…", "open", "Ctrl+O", self.open_dialog)
        A("import_svg", "Import SVG…", "import", "Ctrl+I", self.import_svg_dialog)
        A("save", "Save", "save", "Ctrl+S", self.save)
        A("save_as", "Save As…", "save", "Ctrl+Shift+S", self.save_as)
        A("export_selection", "Export selection as SVG…", "export", None, self.export_selection_svg)
        A("export_gcode", "Export G-code…", "gcode", "Ctrl+E", self.export_gcode)
        A("background", "Background image…", "image", None, self.background_dialog)
        A("quit", "Quit", None, "Ctrl+Q", self.close)
        # edit
        A("undo", "Undo", "undo", "Ctrl+Z", self.undo)
        A("redo", "Redo", "redo", ["Ctrl+Shift+Z", "Ctrl+Y"], self.redo)
        A("cut", "Cut", "cut", "Ctrl+X", self.cut)
        A("copy", "Copy", "copy", "Ctrl+C", self.copy)
        A("paste", "Paste", "paste", "Ctrl+V", self.paste)
        A("duplicate", "Duplicate", "duplicate", "Ctrl+D", self.duplicate)
        A("delete", "Delete", "trash", "Del", self.delete)
        A("select_all", "Select All", None, "Ctrl+A", self.select_all)
        A("scale", "Scale…", "scale", None, self.scale_dialog)
        A("rotate", "Rotate…", "rotate", None, self.rotate_dialog)
        A("skew", "Skew…", "skew", None, self.skew_dialog)
        A("mirror_h", "Mirror horizontally", "mirror", None, lambda: self.mirror(True))
        A("mirror_v", "Mirror vertically", "mirror", None, lambda: self.mirror(False))
        A("separate", "Separate", "separate", None, self.separate)
        A("reverse", "Reverse direction", "reverse", None, self.reverse)
        A("origin", "Move to origin", "origin", None, self.move_to_origin)
        A("prefs", "Preferences…", "settings", "Ctrl+,", self.preferences_dialog)
        # insert
        for kind in SHAPE_KINDS:
            icon = {"rounded_rectangle": "rect", "rectangle": "rect"}.get(kind, kind)
            A(f"insert_{kind}", SHAPE_TITLES[kind] + "…", icon, None,
              lambda k=kind: self.insert_shape(k))
        # CAM
        for op in OPS:
            A(op, OP_TITLES[op] + "…", op, None, lambda o=op: self.run_cam_op(o),
              tip=f"{OP_TITLES[op]} toolpath")
        A("add_tabs", "Add tabs…", "tab", None, self.add_tabs_dialog)
        A("remove_tabs", "Remove tabs", "tab", None, self.remove_tabs)
        A("recalc_all", "Recalculate all", "refresh", None, lambda: self.recalculate(False))
        A("recalc_selected", "Recalculate selected", "refresh", None, lambda: self.recalculate(True))
        A("batch", "Batch edit selected…", "batch", None, self.batch_dialog)
        A("tool_library", "Tool library…", "tools", None, self.edit_tool_library)
        # nesting
        A("nest_boundary", "Set material boundary", "boundary", None, self.set_nest_boundary,
          tip="Use the selected closed path as the sheet of material to nest parts into")
        A("nest_start", "Start nesting…", "nest", None, self.start_nesting,
          tip="Auto-arrange the parts (toolpaths and their paths) inside the material "
              "boundary to save stock — set the boundary first")
        # view
        A("zoom_in", "Zoom in", "zoom_in", ["+", "="], lambda: self.canvas.zoom_in())
        A("zoom_out", "Zoom out", "zoom_out", "-", lambda: self.canvas.zoom_out())
        A("fit", "Fit to view", "fit", "0", lambda: self.canvas.fit_view())
        A("show_grid", "Show grid", "grid", "G", self._toggle_grid, checkable=True)
        A("show_toolpaths", "Show toolpaths", "eye", None, self._toggle_toolpaths, checkable=True)
        A("show_cut_width", "Show cut width", "width", None, self._toggle_cut_width, checkable=True)
        A("snap", "Snap", "magnet", None, self._toggle_snap, checkable=True,
          tip="Snap to grid and local points")
        A("theme", "Toggle dark/light theme", "theme", None, self.toggle_theme)
        A("simulate", "Simulate", "simulate", "Ctrl+R", self.simulate,
          tip="Play the toolpaths in a separate 3D window")
        for k in ("show_grid", "show_toolpaths", "show_cut_width"):
            self.actions[k].setChecked(True)
        # tools (exclusive)
        self.tool_group = QActionGroup(self)
        self.tool_group.setExclusive(True)
        for name, text, key, tip in TOOLS:
            a = A(f"tool_{name}", text, name, key, lambda n=name: self.canvas.set_tool(n),
                  tip=tip)
            a.setCheckable(True)
            self.tool_group.addAction(a)
        self.actions["tool_select"].setChecked(True)
        self.actions["unit_in"] = self._act("unit_in", "Inches", None, None,
                                            lambda: self.set_unit("in"))
        self.actions["unit_mm"] = self._act("unit_mm", "Millimetres", None, None,
                                            lambda: self.set_unit("mm"))
        self.unit_group = QActionGroup(self)
        for k in ("unit_in", "unit_mm"):
            self.actions[k].setCheckable(True)
            self.unit_group.addAction(self.actions[k])

    def _build_menus(self) -> None:
        mb = self.menuBar()
        a = self.actions

        def fill(menu: QMenu, keys):
            for k in keys:
                if k is None:
                    menu.addSeparator()
                else:
                    menu.addAction(a[k])

        m = mb.addMenu("&File")
        fill(m, ["new", "open", "import_svg"])
        self.recent_menu = m.addMenu("Open Recent")
        fill(m, [None, "save", "save_as", None, "export_selection", "export_gcode",
                 None, "background", None, "quit"])
        self._rebuild_recent_menu()
        m = mb.addMenu("&Edit")
        fill(m, ["undo", "redo", None, "cut", "copy", "paste", "duplicate", "delete",
                 "select_all", None, "scale", "rotate", "skew", "mirror_h", "mirror_v",
                 "separate", "reverse", "origin", None, "prefs"])
        m = mb.addMenu("&Insert")
        fill(m, [f"insert_{k}" for k in SHAPE_KINDS])
        self.insert_menu = m
        m = mb.addMenu("&CAM")
        fill(m, ["profile", "pocket", "follow", "drill", None, "add_tabs", "remove_tabs",
                 None, "recalc_all", "recalc_selected", "batch", None, "tool_library",
                 None, "export_gcode"])
        m = mb.addMenu("&Nesting")
        fill(m, ["nest_boundary", "nest_start"])
        m = mb.addMenu("&View")
        fill(m, ["zoom_in", "zoom_out", "fit", None, "show_grid", "show_toolpaths",
                 "show_cut_width", "theme", None])
        um = m.addMenu("Units")
        fill(um, ["unit_in", "unit_mm"])
        m.addSeparator()
        for dock in (self.toolpath_panel, self.properties_panel):
            m.addAction(dock.toggleViewAction())
        m.addSeparator()
        m.addAction(a["simulate"])

    def _text_button(self, action: QAction, primary: bool = False) -> QToolButton:
        b = QToolButton()
        b.setAutoRaise(True)
        b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        if not primary:
            b.setDefaultAction(action)
            return b
        # The accent button needs its icon tinted for the accent background, so
        # it mirrors the action by hand instead of sharing the action's icon.
        b.setObjectName("primary")
        b.setText(action.text().replace("&", "").replace("...", "").replace("…", ""))
        b.setToolTip(action.toolTip())
        b.clicked.connect(action.trigger)
        b.setEnabled(action.isEnabled())
        action.changed.connect(lambda: b.setEnabled(action.isEnabled()))
        self._primary_buttons = getattr(self, "_primary_buttons", []) + [(b, action)]
        self._tint_primary(b, action)
        return b

    def _tint_primary(self, b: QToolButton, action: QAction) -> None:
        name = self._icon_names.get(action, "export") if hasattr(self, "_icon_names") else "export"
        b.setIcon(QIcon(icons.pixmap(name, theme.current().on_accent, 20)))

    @staticmethod
    def _make_scrollable(dock) -> None:
        """Let a dock shrink below its content size (it scrolls instead), so a
        small window isn't forced taller by the stacked side panels."""
        inner = dock.widget()
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.NoFrame)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        area.setWidget(inner)
        area.setMinimumHeight(60)
        dock.setWidget(area)

    def _build_toolbars(self) -> None:
        """Tool palette (left) and command bar (top).

        Both are :class:`WrapToolBar`s: when the window is too small their
        buttons wrap onto extra columns/rows instead of disappearing.
        """
        a = self.actions
        # tool palette (left)
        pal = WrapToolBar("Tools", self, orientation=Qt.Vertical)
        pal.setObjectName("toolPalette")
        pal.setIconSize(QSize(22, 22))
        for name, *_ in TOOLS:
            pal.add_action(a[f"tool_{name}"])
        pal.add_separator()
        for k in ("zoom_in", "zoom_out", "fit"):
            pal.add_action(a[k])
        self.addToolBar(Qt.LeftToolBarArea, pal)
        self.tool_palette = pal

        # command bar (top)
        bar = WrapToolBar("Commands", self, orientation=Qt.Horizontal)
        bar.setObjectName("commandBar")
        bar.setIconSize(QSize(20, 20))
        for k in ("new", "open", "save"):
            bar.add_action(a[k])
        bar.add_separator()
        bar.add_action(a["undo"])
        bar.add_action(a["redo"])
        bar.add_separator()
        ins = QToolButton()
        ins.setText("Insert")
        ins.setIcon(icons.icon("rect"))
        ins.setToolTip("Insert a shape")
        ins.setMenu(self.insert_menu)
        ins.setPopupMode(QToolButton.InstantPopup)
        ins.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        ins.setAutoRaise(True)
        self._insert_button = ins
        bar.add_widget(ins)
        bar.add_separator()
        for op in OPS:
            bar.add_widget(self._text_button(a[op]))
        bar.add_separator()
        bar.add_widget(self._text_button(a["add_tabs"]))
        nest = self._text_button(a["nest_start"])
        nest_menu = QMenu(nest)
        nest_menu.addAction(a["nest_boundary"])
        nest_menu.addAction(a["nest_start"])
        nest.setMenu(nest_menu)
        nest.setPopupMode(QToolButton.MenuButtonPopup)
        bar.add_widget(nest)
        bar.add_action(a["tool_library"])
        bar.add_separator()
        bar.add_widget(self._text_button(a["export_gcode"], primary=True))
        bar.add_widget(self._text_button(a["simulate"]))
        bar.add_stretch()   # view toggles sit at the right end when they fit
        # unit segmented toggle
        self.unit_buttons: dict[str, QToolButton] = {}
        grp = QButtonGroup(self)
        grp.setExclusive(True)
        for u in ("in", "mm"):
            b = QToolButton()
            b.setText(u)
            b.setCheckable(True)
            b.setAutoRaise(True)
            b.setToolTip(f"Work in {'inches' if u == 'in' else 'millimetres'}")
            b.clicked.connect(lambda _c=False, u=u: self.set_unit(u))
            grp.addButton(b)
            bar.add_widget(b)
            self.unit_buttons[u] = b
        self._unit_group = grp
        for k in ("snap", "show_cut_width", "theme"):
            bar.add_action(a[k])
        self.addToolBar(Qt.TopToolBarArea, bar)
        self.command_bar = bar

    def _build_statusbar(self) -> None:
        sb = self.statusBar()
        self.sel_label = QLabel("")
        self.cursor_label = QLabel("X —  Y —")
        self.zoom_label = QLabel("100%")
        self.unit_label = QLabel("")
        for w in (self.sel_label, self.cursor_label, self.zoom_label, self.unit_label):
            w.setMinimumWidth(90)
            w.setContentsMargins(8, 0, 8, 0)
            sb.addPermanentWidget(w)

    def _wire(self) -> None:
        c = self.canvas
        c.selectionChanged.connect(self._on_canvas_selection)
        c.documentEdited.connect(self._on_canvas_edited)
        c.cursorMoved.connect(self._on_cursor)
        c.zoomChanged.connect(self._on_zoom)
        c.toolChanged.connect(self._on_tool_changed)
        c.statusMessage.connect(lambda m: self.statusBar().showMessage(m))
        tp = self.toolpath_panel
        tp.editRequested.connect(self.edit_toolpath)
        tp.deleteRequested.connect(self.delete_toolpath)
        tp.duplicateRequested.connect(self.duplicate_toolpath)
        tp.moveRequested.connect(self.move_toolpath)
        tp.visibilityChanged.connect(self.set_toolpath_visible)
        tp.selectionChanged.connect(self._on_toolpath_selection)
        pp = self.properties_panel
        pp.positionEdited.connect(self._on_position_edited)
        pp.sizeEdited.connect(self._on_size_edited)
        pp.prefToggled.connect(self._on_pref_toggled)

    # ------------------------------------------------------------ settings
    def _restore_settings(self) -> None:
        geo = self.settings.value("geometry")
        if geo is not None:
            self.restoreGeometry(geo)
        state = self.settings.value("windowState")
        if state is not None:
            self.restoreState(state)

    def _save_settings(self) -> None:
        self.settings.setValue("geometry", self.saveGeometry())
        self.settings.setValue("windowState", self.saveState())
        self.settings.setValue("theme", self._theme_name)
        self.settings.sync()

    def recent_files(self) -> list[str]:
        v = self.settings.value("recentFiles", [])
        if isinstance(v, str):
            v = [v]
        return [str(p) for p in (v or [])]

    def _add_recent(self, path: str) -> None:
        files = [p for p in self.recent_files() if p != path]
        files.insert(0, path)
        self.settings.setValue("recentFiles", files[:MAX_RECENT])
        self._rebuild_recent_menu()

    def _rebuild_recent_menu(self) -> None:
        self.recent_menu.clear()
        files = self.recent_files()
        for p in files:
            self.recent_menu.addAction(p, lambda p=p: self.open_file(p))
        self.recent_menu.setEnabled(bool(files))

    # ------------------------------------------------------- refresh plumbing
    def refresh_all(self) -> None:
        """Full resync: canvas, toolpath list, properties, title, action states."""
        self.canvas.refresh()
        self._restore_background()
        self._refresh_panels()
        self._refresh_simulation()

    def _refresh_panels(self) -> None:
        self.toolpath_panel.set_toolpaths(self.doc.toolpaths, self.doc.unit, self.tool_library)
        self.properties_panel.update_from(self.doc)
        self._sync_unit_widgets()
        self._update_title()
        self._update_actions()
        self._update_selection_label()

    def refresh_toolpaths(self) -> None:
        self.canvas.refresh_toolpaths()
        self._refresh_panels()
        self._refresh_simulation()

    def _refresh_simulation(self) -> None:
        """Bring an open simulation window up to date with the document."""
        if self.viewer is not None and self.viewer.isVisible():
            self._viewer_timer.start()

    def _on_selection_changed(self) -> None:
        self.properties_panel.update_from(self.doc)
        self._update_actions()
        self._update_selection_label()

    def _on_canvas_selection(self) -> None:
        self._on_selection_changed()

    def _on_canvas_edited(self, label: str = "") -> None:
        self._refresh_panels()
        self._refresh_simulation()

    def _on_cursor(self, x: float, y: float) -> None:
        d = 4 if self.doc.unit == "in" else 2
        self.cursor_label.setText(f"X {x:.{d}f}  Y {y:.{d}f}")

    def _on_zoom(self, ppu: float) -> None:
        # px per unit -> percent relative to 96 dpi-ish baseline
        base = 96.0 if self.doc.unit == "in" else 96.0 / 25.4
        self.zoom_label.setText(f"{ppu / base * 100:.0f}%")

    def _on_tool_changed(self, name: str) -> None:
        act = self.actions.get(f"tool_{name}")
        if act is not None and not act.isChecked():
            act.setChecked(True)
        self.statusBar().showMessage(TOOL_HINTS.get(name, ""))

    def _update_selection_label(self) -> None:
        ids = self.doc.selected_ids()
        self.sel_label.setText(f"{len(ids)} selected" if ids else "Nothing selected")
        self.unit_label.setText(self.doc.unit)

    def _update_title(self) -> None:
        self.setWindowTitle(f"SnakeKAM — {file_name_of(self.current_file)}[*]")
        self.setWindowModified(bool(self.doc.modified))

    def _sync_unit_widgets(self) -> None:
        u = self.doc.unit
        self.actions[f"unit_{u}"].setChecked(True)
        if hasattr(self, "unit_buttons"):
            self.unit_buttons[u].setChecked(True)
        prefs = self.doc.prefs
        snap = self.actions["snap"]
        snap.blockSignals(True)
        snap.setChecked(bool(prefs.snap_local or prefs.snap_to_grid))
        snap.blockSignals(False)

    def _update_actions(self) -> None:
        d, a = self.doc, self.actions
        has_sel = bool(d.selection)
        has_paths = bool(d.path_ids())
        has_tp = bool(d.toolpaths)
        a["undo"].setEnabled(d.can_undo())
        a["undo"].setText(f"Undo {d.undo_label()}".strip())
        a["redo"].setEnabled(d.can_redo())
        a["redo"].setText(f"Redo {d.redo_label()}".strip())
        for k in ("cut", "copy", "duplicate", "delete", "scale", "rotate", "skew",
                  "mirror_h", "mirror_v", "separate", "reverse", "export_selection",
                  "nest_boundary"):
            a[k].setEnabled(has_sel)
        a["paste"].setEnabled(bool(d.clipboard))
        a["select_all"].setEnabled(has_paths)
        a["origin"].setEnabled(has_paths)
        for op in OPS:
            a[op].setEnabled(has_paths)
        any_processed = any(tp.result is not None and tp.result.processed for tp in d.toolpaths)
        for k in ("add_tabs", "remove_tabs", "recalc_all", "recalc_selected", "batch",
                  "nest_start"):
            a[k].setEnabled(has_tp)
        a["recalc_selected"].setEnabled(any(tp.active for tp in d.toolpaths))
        a["batch"].setEnabled(any(tp.active for tp in d.toolpaths))
        a["export_gcode"].setEnabled(any_processed)
        a["simulate"].setEnabled(any_processed)
        a["save"].setEnabled(True)

    def refresh_icons(self) -> None:
        for act, name in self._icon_names.items():
            act.setIcon(icons.icon(name))
        self._insert_button.setIcon(icons.icon("rect"))
        for b, act in getattr(self, "_primary_buttons", []):
            self._tint_primary(b, act)
        for p in (self.toolpath_panel, self.properties_panel):
            p.refresh_icons()

    # ------------------------------------------------------------- messages
    def _error(self, text: str, title: str = "SnakeKAM") -> None:
        QMessageBox.warning(self, title, text)

    def _info(self, text: str, ms: int = 5000) -> None:
        self.statusBar().showMessage(text, ms)

    def _busy(self):
        class _Wait:
            def __enter__(s):
                QApplication.setOverrideCursor(Qt.WaitCursor)

            def __exit__(s, *exc):
                QApplication.restoreOverrideCursor()
        return _Wait()

    # ------------------------------------------------------------ documents
    def _set_document(self, doc: Document, path: str | None = None) -> None:
        self.doc = doc
        self.current_file = path
        self._sync_remembered()
        self._viewer_refit = True
        self.canvas.set_document(doc)
        self.refresh_all()
        self.canvas.fit_view()
        if path:
            self._add_recent(path)

    def _confirm_discard(self) -> bool:
        if not self.doc.modified:
            return True
        r = QMessageBox.question(
            self, "Unsaved changes", "Save changes to the current document?",
            QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
        if r == QMessageBox.Cancel:
            return False
        if r == QMessageBox.Save:
            return self.save()
        return True

    def new_document(self) -> bool:
        if not self._confirm_discard():
            return False
        doc = Document(unit=self.doc.unit, import_dpi=self.doc.prefs.import_dpi)
        doc.prefs = replace(self.doc.prefs)
        self._set_document(doc, None)
        return True

    def open_dialog(self) -> None:
        if not self._confirm_discard():
            return
        path, _ = QFileDialog.getOpenFileName(self, "Open", "", FILE_FILTER)
        if path:
            self.open_file(path, confirm=False)

    def open_file(self, path: str, confirm: bool = True) -> bool:
        if confirm and not self._confirm_discard():
            return False
        try:
            with open(path, "r", encoding="utf-8-sig") as f:
                head = f.read()
            doc = load_project(path, unit=self.doc.unit, import_dpi=self.doc.prefs.import_dpi)
        except (OSError, ValueError, Exception) as exc:  # noqa: BLE001 - malformed files
            self._error(f"Could not open '{path}': {exc}", "Open")
            return False
        is_project = PROJECT_NS in head or "<cutobject" in head
        self._set_document(doc, path if is_project else None)
        if not is_project:
            self.doc.modified = False
            self._update_title()
        return True

    def import_svg_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Import SVG", "", "SVG files (*.svg)")
        if path:
            self.import_svg(path)

    def import_svg(self, path: str) -> list[int]:
        try:
            ids = self.doc.load_svg(path, record=True)
        except Exception as exc:  # noqa: BLE001
            self._error(f"Could not import '{path}': {exc}", "Import SVG")
            return []
        self.doc.checkpoint_label("Import SVG")
        self.doc.set_selection(ids)
        self.refresh_all()
        self.canvas.fit_view()
        return ids

    def load_paths(self, paths) -> None:
        """Add geometry Paths (inches, as from ``parse_svg``) to the document."""
        self.doc.add_svg_paths(paths)
        self.refresh_all()
        self.canvas.fit_view()

    def save(self) -> bool:
        if not self.current_file:
            return self.save_as()
        return self._write_project(self.current_file)

    def save_as(self) -> bool:
        default = self.current_file or "untitled.svg"
        path, _ = QFileDialog.getSaveFileName(self, "Save project", default,
                                              "SnakeKAM project (*.svg)")
        if not path:
            return False
        if not os.path.splitext(path)[1]:
            path += ".svg"
        return self._write_project(path)

    def _write_project(self, path: str) -> bool:
        try:
            save_project(self.doc, path)
        except OSError as exc:
            self._error(f"Could not save '{path}': {exc}", "Save")
            return False
        self.current_file = path
        self._add_recent(path)
        self._update_title()
        self._info(f"Saved {path}")
        return True

    def export_selection_svg(self) -> None:
        ids = self.doc.selected_ids()
        if not ids:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export selection as SVG", "selection.svg",
                                              "SVG (*.svg)")
        if path:
            try:
                export_svg(self.doc, path, ids)
            except OSError as exc:
                self._error(str(exc), "Export SVG")

    def background_dialog(self) -> None:
        cur = self.canvas.background_image()
        dlg = BackgroundDialog(self.doc.unit, cur, self)
        if dlg.exec() != QDialog.Accepted:
            return
        fn, ppu, op = dlg.values()
        self.set_background(fn, ppu, op)

    def set_background(self, filename, ppu: float, opacity: float) -> None:
        self.canvas.set_background_image(filename, ppu, opacity)
        # persisted with the project (Document.prefs.background)
        self.doc.prefs.background = self.canvas.background_image()
        self.doc.modified = True
        self._update_title()

    def _restore_background(self) -> None:
        import os
        bg = self.doc.prefs.background
        cur = self.canvas.background_image()

        def norm(d):
            if not d:
                return None
            return (d.get("filename"), round(float(d.get("px_per_unit", 96.0)), 9),
                    round(float(d.get("opacity", 0.5)), 6),
                    tuple(round(float(v), 9) for v in d.get("origin", (0.0, 0.0))))
        if norm(bg) == norm(cur):
            return            # already in sync (refresh_all calls this often)
        if bg and bg.get("filename") and os.path.exists(bg["filename"]):
            self.canvas.set_background_image(bg["filename"], bg.get("px_per_unit", 96.0),
                                             bg.get("opacity", 0.5),
                                             tuple(bg.get("origin", (0.0, 0.0))))
        else:
            self.canvas.set_background_image(None, 96.0, 0.5)

    def closeEvent(self, event) -> None:  # noqa: N802
        if not self._confirm_discard():
            event.ignore()
            return
        self._viewer_timer.stop()
        if self.viewer is not None:
            self.viewer.close()
        self._save_settings()
        event.accept()

    # ----------------------------------------------------------- G-code export
    def export_gcode(self) -> None:
        if not any(tp.result is not None and tp.result.processed for tp in self.doc.toolpaths):
            self._error("Please generate a toolpath first.", "Export G-code")
            return
        dlg = ExportGcodeDialog(self.doc, self)
        if dlg.exec() != QDialog.Accepted:
            return
        tps = dlg.selected_toolpaths()
        gcode = self.doc.to_gcode(tps)
        if gcode is None:
            self._error("Nothing to export.", "Export G-code")
            return
        base = os.path.splitext(self.current_file)[0] + ".gcode" if self.current_file else "output.gcode"
        path, _ = QFileDialog.getSaveFileName(self, "Export G-code", base,
                                              "G-code (*.gcode *.nc *.ngc *.tap);;All files (*)")
        if path:
            self.write_gcode(path, gcode)

    def write_gcode(self, path: str, gcode: str) -> bool:
        try:
            with open(path, "w", newline="", encoding="utf-8") as f:   # keep \r\n
                f.write(gcode)
        except OSError as exc:
            self._error(f"Could not write '{path}': {exc}", "Export G-code")
            return False
        self._info(f"Exported {len(gcode.splitlines())} lines to {path}")
        return True

    # ------------------------------------------------------------- edit actions
    def undo(self) -> None:
        if self.doc.undo():
            self.canvas.refresh()
            self._refresh_panels()
            self._refresh_simulation()

    def redo(self) -> None:
        if self.doc.redo():
            self.canvas.refresh()
            self._refresh_panels()
            self._refresh_simulation()

    def _after_edit(self) -> None:
        self.refresh_all()

    def copy(self) -> None:
        n = self.doc.copy_selected()
        self._update_actions()
        if n:
            self._info(f"Copied {n} path(s)")

    def cut(self) -> None:
        if self.doc.cut_selected():
            self._after_edit()

    def paste(self) -> None:
        at = self.canvas.mouse_world_pos() if self.canvas.underMouse() else None
        if self.doc.paste(at=at):
            self._after_edit()

    def duplicate(self) -> None:
        if self.doc.duplicate_selected():
            self._after_edit()

    def delete(self) -> None:
        if self.doc.selection:
            self.doc.delete_selected()
            self._after_edit()

    def select_all(self) -> None:
        self.doc.select_all()
        self.canvas.refresh_selection()
        self._on_selection_changed()

    def scale_dialog(self) -> None:
        dlg = ScaleDialog(self)
        if dlg.exec() == QDialog.Accepted:
            sx, sy = dlg.factors()
            self.doc.scale_selected(sx, sy)
            self._after_edit()

    def rotate_dialog(self) -> None:
        dlg = RotateDialog(self)
        if dlg.exec() == QDialog.Accepted:
            self.doc.rotate_selected(dlg.degrees())
            self._after_edit()

    def skew_dialog(self) -> None:
        dlg = SkewDialog(self)
        if dlg.exec() == QDialog.Accepted:
            sx, sy = dlg.factors()
            self.doc.skew_selected(sx, sy)
            self._after_edit()

    def mirror(self, horizontal: bool) -> None:
        self.doc.mirror_selected(horizontal)
        self._after_edit()

    def separate(self) -> None:
        self.doc.separate_selected()
        self._after_edit()

    def reverse(self) -> None:
        self.doc.reverse_selected()
        self._after_edit()

    def move_to_origin(self) -> None:
        self.doc.zero_selected()
        self._after_edit()

    def preferences_dialog(self) -> None:
        dlg = PreferencesDialog(self.doc, self)
        if dlg.exec() != QDialog.Accepted:
            return
        self.apply_preferences(dlg)

    def apply_preferences(self, dlg: PreferencesDialog) -> None:
        regen = dlg.apply_to(self.doc.prefs)
        self.doc.modified = True
        if regen and self.doc.toolpaths:
            with self._busy():
                self.doc.regenerate_all()
        self.refresh_all()

    def _on_pref_toggled(self, key: str, on: bool) -> None:
        setattr(self.doc.prefs, key, on)
        self.doc.modified = True
        if key == "arc_fitting" and self.doc.toolpaths:
            with self._busy():
                self.doc.regenerate_all()
            self.refresh_toolpaths()
        else:
            self._sync_unit_widgets()
            self._update_title()

    # ---------------------------------------------------------- properties panel
    def _on_position_edited(self, x: float, y: float) -> None:
        ids = self.doc.selected_ids()
        b = self.doc.bounds(ids)
        if b is None:
            return
        self.doc.move_paths(ids, x - b[0], y - b[1])
        self._after_edit()

    def _on_size_edited(self, w: float, h: float) -> None:
        ids = self.doc.selected_ids()
        b = self.doc.bounds(ids)
        if b is None:
            return
        ow, oh = b[2] - b[0], b[3] - b[1]
        sx = w / ow if ow > 1e-12 and w > 0 else 1.0
        sy = h / oh if oh > 1e-12 and h > 0 else 1.0
        self.doc.transform_paths(ids, Affine.scaling(sx, sy, (b[0], b[1])), "Resize")
        self._after_edit()

    # ------------------------------------------------------------- insert shape
    def _view_center(self) -> tuple[float, float]:
        """World coordinates of the centre of the visible canvas.

        The canvas scene *is* the world frame (the Y flip lives in the view
        transform), so ``mapToScene`` already yields world coordinates."""
        p = self.canvas.mapToScene(self.canvas.viewport().rect().center())
        return (p.x(), p.y())

    def insert_shape(self, kind: str) -> list[int]:
        dlg = ShapeDialog(kind, self.doc.unit, self)
        if dlg.exec() != QDialog.Accepted:
            return []
        path = dlg.make_path(self._view_center())
        ids = self.doc.add_paths([path], label=f"Insert {SHAPE_TITLES[kind].lower()}")
        self.refresh_all()
        return ids

    # ------------------------------------------------------------------- CAM ops
    def _sync_remembered(self) -> None:
        """Express remembered params in the document unit (it may change via undo)."""
        if self._params_unit != self.doc.unit:
            f = conversion_factor(self._params_unit, self.doc.unit)
            self._last_params = {op: convert_params(p, f) for op, p in self._last_params.items()}
            self._params_unit = self.doc.unit

    def _default_params(self, op: str) -> CutParams:
        self._sync_remembered()
        p = self._last_params.get(op)
        return p if p is not None else default_params(op, self.doc.unit)

    def run_cam_op(self, op: str) -> object:
        doc = self.doc
        ids = doc.selected_ids()
        if op in ("profile", "pocket"):
            closed = [i for i in ids if doc.is_closed(i)]
            if not closed:
                self._error("Please select at least one closed path", OP_TITLES[op])
                return None
            if len(closed) != len(ids):          # AS3 deselects open paths
                doc.set_selection(closed)
                self.canvas.refresh_selection()
                self._on_selection_changed()
            ids = closed
        elif not ids:
            self._error("Please select at least one path", OP_TITLES[op])
            return None
        dlg = CutParamsDialog(op, self._default_params(op), self.doc.unit, self,
                              library=self.tool_library,
                              default_name=doc.next_toolpath_name(op))
        if dlg.exec() != QDialog.Accepted:
            return None
        params = dlg.params()
        self._last_params[op] = params
        with self._busy():
            tp = doc.generate(op, params, ids)
        for t in doc.toolpaths:
            t.active = t is tp
        if tp.result is None or not tp.result.processed:
            self._info(f"The {op} toolpath could not be calculated for this selection")
        self.refresh_toolpaths()
        self.toolpath_panel.set_selected([tp])
        return tp

    def edit_toolpath(self, tp) -> None:
        dlg = CutParamsDialog(tp.op, tp.params, self.doc.unit, self,
                              library=self.tool_library, editing=True)
        if dlg.exec() != QDialog.Accepted:
            return
        with self._busy():
            self.doc.update_toolpath(tp, params=dlg.params())
        self.refresh_toolpaths()

    def delete_toolpath(self, tp) -> None:
        self.doc.delete_toolpath(tp)
        self.refresh_toolpaths()
        self.canvas.set_highlighted_toolpath(None)

    def duplicate_toolpath(self, tp) -> None:
        p = replace(tp.params, name=f"{tp.name} copy")
        with self._busy():
            self.doc.generate(tp.op, p, list(tp.target_ids))
        self.refresh_toolpaths()

    def move_toolpath(self, tp, delta: int) -> None:
        self.doc.move_toolpath(tp, delta)
        self.refresh_toolpaths()
        self.toolpath_panel.set_selected([tp])

    def set_toolpath_visible(self, tp, visible: bool) -> None:
        self.doc.set_visible(tp, visible)
        self.canvas.refresh_toolpaths()
        self.toolpath_panel.set_toolpaths(self.doc.toolpaths, self.doc.unit, self.tool_library)
        self._refresh_simulation()

    def _on_toolpath_selection(self, tps: list) -> None:
        for t in self.doc.toolpaths:
            t.active = any(t is s for s in tps)
        self.canvas.set_highlighted_toolpath(tps[0].id if tps else None)
        self._update_actions()

    def add_tabs_dialog(self) -> None:
        tps = self._tab_candidates()
        if not tps:
            self._error("Please select at least one calculated profile operation", "Add tabs")
            return
        dlg = TabsDialog(self.doc.unit, self)
        if dlg.exec() != QDialog.Accepted:
            return
        spacing, width, height = dlg.values()
        with self._busy():
            count = self.doc.add_tabs(tps, spacing, width, height)
        self.refresh_toolpaths()
        bare = sum(len(tp.result.rootpath.get_children()) - len(tp.tabs) for tp in tps)
        if bare:
            self._error(f"{bare} outline(s) are too short for tabs of this width, so nothing "
                        "holds those parts. Try a smaller width.", "Add tabs")
        else:
            self._info(f"Added {count} tab(s)")

    def _tab_candidates(self) -> list:
        ok = [tp for tp in self.doc.toolpaths if tp.op == "profile"
              and tp.result is not None and tp.result.processed]
        active = [tp for tp in ok if tp.active]
        return active or ok

    def remove_tabs(self) -> None:
        tps = [tp for tp in self.doc.toolpaths if tp.op == "profile"]
        active = [tp for tp in tps if tp.active]
        self.doc.clear_tabs(active or tps)
        self.refresh_toolpaths()

    def recalculate(self, only_selected: bool) -> None:
        with self._busy():
            self.doc.regenerate_all(only_active=only_selected)
        self.refresh_toolpaths()

    def batch_dialog(self) -> None:
        tps = [tp for tp in self.doc.toolpaths if tp.active]
        if not tps:
            self._error("Please select at least one toolpath", "Batch edit")
            return
        dlg = BatchDialog(self.doc.unit, tps[-1].params, self)
        if dlg.exec() != QDialog.Accepted:
            return
        changes = dlg.changes()
        if not changes:
            return
        with self._busy():
            self.doc.batch_update(tps, **changes)
        self.refresh_toolpaths()

    def edit_tool_library(self) -> None:
        dlg = ToolLibraryDialog(self.tool_library, self.doc.unit, self.doc.toolpaths, self)
        if dlg.exec() == QDialog.Accepted:
            self._refresh_panels()

    # --------------------------------------------------------------------- nesting
    def set_nest_boundary(self) -> None:
        ids = self.doc.selected_ids()
        if len(ids) != 1:
            self._error("Please specify exactly one closed path to act as the material boundary",
                        "Nesting")
        elif not self.doc.is_closed(ids[0]):
            self._error("The selected path is not a closed path", "Nesting")
        else:
            self.doc.set_nest_boundary(ids[0])
            self.canvas.refresh()
            self._info("Material boundary set")

    def start_nesting(self, options: dict | None = None):
        from ..nest import boundary_ring
        try:
            boundary_ring(self.doc)
        except ValueError as exc:
            msg = str(exc)
            if self.doc.nest_boundary_id is None:
                msg += ("\n\nNesting arranges your parts inside a sheet of material. "
                        "Draw or import the sheet outline, select it, and choose "
                        "Nesting → Set material boundary (also in the Start nesting "
                        "button's drop-down). Then create toolpaths for the parts and "
                        "start nesting.")
            self._error(msg, "Nesting")
            return None
        if options is None:
            dlg = NestDialog(self.doc.unit, self)
            if dlg.exec() != QDialog.Accepted:
                return None
            options = dlg.options()
        prog = NestProgressDialog(self.doc, options, self)
        res = prog.exec_nest()
        if prog.error:
            self._error(prog.error, "Nesting")
            return None
        if res is None:
            return None
        self.apply_nest_result(res)
        return res

    def apply_nest_result(self, res) -> None:
        from ..nest import apply_nest
        moved = apply_nest(self.doc, res.parts, res)
        self.refresh_all()
        extra = " (cancelled)" if res.cancelled else ""
        self._info(f"Nesting{extra}: {res.utilization * 100:.1f}% material used, "
                   f"{len(res.unplaced)} part(s) unplaced, {len(moved)} path(s) moved", 10000)

    # ------------------------------------------------------------------- view
    def _toggle_grid(self, on: bool) -> None:
        self.canvas.set_grid_visible(on)

    def _toggle_toolpaths(self, on: bool) -> None:
        self.canvas.set_show_toolpaths(on)

    def _toggle_cut_width(self, on: bool) -> None:
        self.canvas.set_show_cut_width(on)

    def _toggle_snap(self, on: bool) -> None:
        self.doc.prefs.snap_local = on
        self.doc.prefs.snap_to_grid = on
        self.properties_panel.update_from(self.doc)

    def toggle_theme(self) -> None:
        self.set_theme("light" if self._theme_name == "dark" else "dark")

    def set_theme(self, name: str) -> None:
        self._theme_name = name
        theme.apply(QApplication.instance(), name)
        self.canvas.apply_theme()
        self.refresh_icons()
        if self.viewer is not None:
            self.viewer.apply_theme()
        self.settings.setValue("theme", name)

    def set_unit(self, new_unit: str) -> None:
        if new_unit == self.doc.unit:
            self._sync_unit_widgets()
            return
        self.doc.set_unit(new_unit, record=True)
        self._viewer_refit = True
        self.refresh_all()
        self.canvas.fit_view()

    # ------------------------------------------------------------------- simulation
    def simulate(self) -> None:
        gcode = self.doc.to_gcode()
        if gcode is None:
            self._info("No visible toolpaths to simulate", 3000)
            return
        if self.viewer is None:
            self.viewer = GcodeViewer(settings=self.settings)
        self._viewer_timer.stop()
        self._viewer_refit = False
        self.viewer.show_gcode(gcode, self._simulation_title(), self._tool_diameters())
        self.viewer.show()
        self.viewer.raise_()
        self.viewer.activateWindow()

    def _simulation_title(self) -> str:
        return f"Simulation of {file_name_of(self.current_file)}"

    def _tool_diameters(self) -> dict[int, float]:
        """T number -> diameter, numbered as the post-processor does."""
        diameters = {tp.result.tooldiameter for tp in self.doc.toolpaths
                     if tp.visible and tp.result is not None and tp.result.processed}
        return dict(enumerate(sorted(diameters, reverse=True)))

    def _update_viewer(self) -> None:
        v = self.viewer
        if v is None or not v.isVisible() or v.current_file:
            return              # closed, or showing a file the user opened there
        gcode = self.doc.to_gcode()
        if gcode is None:
            v.clear("No visible toolpaths to simulate")
            self._viewer_refit = True
            return
        v.update_gcode(gcode, self._simulation_title(), self._tool_diameters(),
                       fit=self._viewer_refit)
        self._viewer_refit = False


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)
    app = QApplication.instance() or QApplication(argv)
    app.setApplicationName("SnakeKAM")
    app.setOrganizationName("SnakeKAM")
    settings = QSettings("SnakeKAM", "SnakeKAM")
    theme.apply(app, str(settings.value("theme", "dark")))
    window = MainWindow(settings=settings)
    window.show()
    if len(argv) > 1 and os.path.exists(argv[1]):
        QTimer.singleShot(0, lambda: window.open_file(argv[1], confirm=False))
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
