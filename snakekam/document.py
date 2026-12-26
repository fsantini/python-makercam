"""The document / project model — the shared core for the GUI and CLI.

A :class:`Document` owns the imported paths (with stable integer ids and a
selection set) and a list of :class:`Toolpath`s.  Each toolpath records the
operation, its parameters, and which paths it targets; its :class:`CutResult`
is cached and regenerated whenever the inputs change.

This is deliberately GUI-free so it can be unit-tested and reused by the CLI.
It centralizes the tricky invariants:

  * **Import seam** — ``snakekam.io.load_svg`` yields geometry in *inches*; the
    document reconciles imported paths to its active unit on add.
  * **Unit switch** — rescales *all* geometry and every toolpath's parameters
    so physical size is preserved, then regenerates toolpaths.
  * **Unit-correct tolerance** — operations are always run with the active
    unit's linearization tolerance (see :mod:`snakekam.units`), never the
    inch-scale default.
  * **Cascade** — deleting a path drops toolpaths that would be left with no
    target and regenerates the rest.
"""

from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field, replace as dc_replace

from .geometry.path import Path
from .geometry.transform import (Affine, scale_path, transform_path,
                                 translate_path, clone_path)
from .cam.params import CutParams, GcodeConfig
from .cam.loops import CutResult
from .cam import profile, pocket, follow, drill
from .postprocess import process
from .units import profile as unit_profile, conversion_factor, convert_params

_OPS = {"profile": profile, "pocket": pocket, "follow": follow, "drill": drill}


@dataclass
class Preferences:
    """User preferences (port of the AS3 Preferences dialog / ``Global``).

    Lengths are in the document unit.  ``tolerance`` / ``precision`` of
    ``None`` mean "use the unit default" from :mod:`snakekam.units`.
    """

    import_dpi: float = 96.0
    tolerance: float | None = None      # machining (linearization) tolerance
    precision: int | None = None        # G-code decimals
    snap_to_grid: bool = False          # snap drawing/editing to the grid
    snap_local: bool = True             # snap to other paths' points (Global.localsnap)
    separate_toolpaths: bool = False    # one toolpath per boundary (Global.separatetoolpaths)
    nest_bitmap_size: int = 200         # nesting raster resolution (Global.nestbitmapsize)
    arc_fitting: bool = True            # emit G2/G3 arcs where the toolpath allows
    # background tracing image: {"filename", "px_per_unit", "opacity", "origin"}
    background: dict | None = None


@dataclass
class TabSpec:
    """A holding tab on one loop of a profile toolpath (port of Tab.as).

    ``location`` is the arc-length distance along the loop where the tab
    starts; ``width`` is the tool travel along the loop, which leaves ``width``
    minus one tool diameter of material; ``height`` is how far the tab rises
    above ``targetdepth``.
    """

    location: float
    width: float
    height: float


def merge_tabs(specs, length: float) -> list[TabSpec]:
    """Merge overlapping tabs (CutPath.tabUp) and clamp to the loop."""
    out: list[TabSpec] = []
    for s in sorted(specs, key=lambda s: s.location):
        w = min(s.width, length)
        loc = max(0.0, min(length - w, s.location))
        if out and loc <= out[-1].location + out[-1].width:
            last = out[-1]
            end = max(last.location + last.width, loc + w)
            out[-1] = TabSpec(last.location, min(end - last.location, length),
                              max(last.height, s.height))
        else:
            out.append(TabSpec(loc, w, s.height))
    return out


@dataclass
class Toolpath:
    id: int
    op: str
    params: CutParams
    target_ids: list[int]
    name: str
    visible: bool = True
    result: CutResult | None = None
    # tabs per loop, keyed by the loop's index in result.rootpath.get_children()
    tabs: dict[int, list[TabSpec]] = field(default_factory=dict)
    active: bool = False                # "selected" in the toolpath list (batch ops)


class Document:
    def __init__(self, unit: str, import_dpi: float = 96.0):
        if unit not in ("in", "mm"):
            raise ValueError(f"unit must be 'in' or 'mm', got {unit!r}")
        self.unit = unit
        self.prefs = Preferences(import_dpi=import_dpi)
        self._paths: dict[int, Path] = {}
        self._order: list[int] = []
        self.toolpaths: list[Toolpath] = []
        self.selection: set[int] = set()
        self._next_pid = 0
        self._next_tid = 0
        self.nest_boundary_id: int | None = None   # material boundary for nesting
        self.clipboard: list[Path] = []
        self._undo: list[tuple[str, dict]] = []
        self._redo: list[tuple[str, dict]] = []
        self.max_undo = 100
        self.modified = False

    # -- preferences ---------------------------------------------------------
    @property
    def import_dpi(self) -> float:
        return self.prefs.import_dpi

    @import_dpi.setter
    def import_dpi(self, value: float) -> None:
        self.prefs.import_dpi = float(value)

    @property
    def tolerance(self) -> float:
        """Effective machining tolerance (preference override or unit default)."""
        t = self.prefs.tolerance
        return t if t else unit_profile(self.unit).tolerance

    @property
    def precision(self) -> int:
        p = self.prefs.precision
        return p if p is not None else unit_profile(self.unit).precision

    # -- undo / redo (snapshot based; port of Global.undoPush/undoAction) -----
    def _snapshot(self) -> dict:
        # CutResults are treated as immutable once generated, so they are
        # shared between snapshots; everything the user can edit is copied.
        return {
            "unit": self.unit,
            "prefs": copy.deepcopy(self.prefs),
            "paths": {pid: clone_path(p) for pid, p in self._paths.items()},
            "order": list(self._order),
            "selection": set(self.selection),
            "toolpaths": [dc_replace(tp, params=dc_replace(tp.params),
                                     target_ids=list(tp.target_ids),
                                     tabs=copy.deepcopy(tp.tabs))
                          for tp in self.toolpaths],
            "next": (self._next_pid, self._next_tid),
            "nest": self.nest_boundary_id,
        }

    def _restore(self, snap: dict) -> None:
        if snap["unit"] != self.unit:       # the clipboard isn't part of snapshots
            f = conversion_factor(self.unit, snap["unit"])
            for p in self.clipboard:
                scale_path(p, f)
        self.unit = snap["unit"]
        self.prefs = copy.deepcopy(snap["prefs"])
        self._paths = {pid: clone_path(p) for pid, p in snap["paths"].items()}
        self._order = list(snap["order"])
        self.selection = set(snap["selection"])
        self.toolpaths = [dc_replace(tp, params=dc_replace(tp.params),
                                     target_ids=list(tp.target_ids),
                                     tabs=copy.deepcopy(tp.tabs))
                          for tp in snap["toolpaths"]]
        self._next_pid, self._next_tid = snap["next"]
        self.nest_boundary_id = snap["nest"]
        for tp in self.toolpaths:
            self._apply_tabs(tp)
        self.modified = True

    def checkpoint(self, label: str = "") -> None:
        """Record the current state so the next change can be undone.

        Every public mutating method calls this itself (``record=True``).
        Interactive edits (dragging) call it once at drag start and then
        mutate with ``record=False``.
        """
        self._undo.append((label, self._snapshot()))
        if len(self._undo) > self.max_undo:
            self._undo.pop(0)
        self._redo.clear()
        self.modified = True

    def can_undo(self) -> bool:
        return bool(self._undo)

    def can_redo(self) -> bool:
        return bool(self._redo)

    def undo_label(self) -> str:
        return self._undo[-1][0] if self._undo else ""

    def redo_label(self) -> str:
        return self._redo[-1][0] if self._redo else ""

    def undo(self) -> bool:
        if not self._undo:
            return False
        label, snap = self._undo.pop()
        self._redo.append((label, self._snapshot()))
        self._restore(snap)
        return True

    def redo(self) -> bool:
        if not self._redo:
            return False
        label, snap = self._redo.pop()
        self._undo.append((label, self._snapshot()))
        self._restore(snap)
        return True

    def clear_history(self) -> None:
        self._undo.clear()
        self._redo.clear()

    # -- unit profile ------------------------------------------------------
    @property
    def unit_profile(self):
        return unit_profile(self.unit)

    # -- paths -------------------------------------------------------------
    def path_ids(self) -> list[int]:
        return list(self._order)

    def paths(self) -> list[Path]:
        return [self._paths[i] for i in self._order]

    def items(self) -> list[tuple[int, Path]]:
        return [(i, self._paths[i]) for i in self._order]

    def get_path(self, pid: int) -> Path:
        return self._paths[pid]

    def add_path(self, path: Path, source_unit: str | None = None,
                 record: bool = False) -> int:
        """Add a path, converting from ``source_unit`` (default: document unit).

        ``record`` pushes an undo checkpoint first (off by default because
        bulk adds — SVG import, paste — checkpoint once themselves).
        """
        if record:
            self.checkpoint("Add path")
        self.modified = True
        if source_unit is None:
            source_unit = self.unit
        f = conversion_factor(source_unit, self.unit)
        if f != 1.0:
            scale_path(path, f)
        self._next_pid += 1
        pid = self._next_pid
        self._paths[pid] = path
        self._order.append(pid)
        return pid

    def add_svg_paths(self, paths_in_inches: list[Path], record: bool = False) -> list[int]:
        """Add paths straight from ``load_svg`` (which yields inches)."""
        if record:
            self.checkpoint("Import")
        return [self.add_path(p, source_unit="in") for p in paths_in_inches]

    def load_svg(self, filename: str, record: bool = False) -> list[int]:
        from .io import load_svg
        paths = load_svg(filename, resolution=self.import_dpi)  # inches
        return self.add_svg_paths(paths, record=record)

    def add_paths(self, paths: list[Path], label: str = "Add", select: bool = True,
                  record: bool = True) -> list[int]:
        """Add document-unit paths (shapes, pen/sketch output, paste) as one undo step."""
        if record:
            self.checkpoint(label)
        ids = [self.add_path(p) for p in paths]
        if select:
            self.selection = set(ids)
        return ids

    def replace_path(self, pid: int, path: Path, regenerate: bool = True,
                     record: bool = True) -> None:
        """Swap the geometry of an existing path (node edits, transforms)."""
        if record:
            self.checkpoint("Edit path")
        self._paths[pid] = path
        self.modified = True
        if regenerate:
            self.paths_changed([pid])

    def paths_changed(self, pids) -> None:
        """Regenerate every toolpath that targets any of ``pids``."""
        pids = set(pids)
        for tp in self.toolpaths:
            if pids.intersection(tp.target_ids):
                self.regenerate(tp)

    def remove_path(self, pid: int, record: bool = False) -> None:
        if record:
            self.checkpoint("Delete")
        self.modified = True
        if self.nest_boundary_id == pid:
            self.nest_boundary_id = None
        self._paths.pop(pid, None)
        if pid in self._order:
            self._order.remove(pid)
        self.selection.discard(pid)
        # cascade: drop toolpaths that would have no target; regenerate the rest
        surviving: list[Toolpath] = []
        for tp in self.toolpaths:
            if pid in tp.target_ids:
                tp.target_ids = [i for i in tp.target_ids if i != pid]
                if not tp.target_ids:
                    continue  # nothing left to cut -> delete
                self.regenerate(tp)
            surviving.append(tp)
        self.toolpaths = surviving

    # -- selection ---------------------------------------------------------
    def select(self, pid: int, additive: bool = False) -> None:
        if not additive:
            self.selection.clear()
        if pid in self._paths:
            self.selection.add(pid)

    def set_selection(self, pids) -> None:
        self.selection = {p for p in pids if p in self._paths}

    def clear_selection(self) -> None:
        self.selection.clear()

    def select_all(self) -> None:
        self.selection = set(self._order)

    def selected_ids(self) -> list[int]:
        return [i for i in self._order if i in self.selection]

    def is_closed(self, pid: int) -> bool:
        return bool(self._paths[pid].closed)

    def bounds(self, pids=None):
        """World bounds ``(minx, miny, maxx, maxy)`` of ``pids`` (default: all), or None."""
        pids = self._order if pids is None else pids
        boxes = [self._paths[i].bounds(self.tolerance) for i in pids if i in self._paths]
        boxes = [b for b in boxes if b is not None]
        if not boxes:
            return None
        return (min(b[0] for b in boxes), min(b[1] for b in boxes),
                max(b[2] for b in boxes), max(b[3] for b in boxes))

    # -- path editing (Edit menu) ---------------------------------------------
    def move_paths(self, pids, dx: float, dy: float, record: bool = True,
                   regenerate: bool = True) -> None:
        """Translate paths by (dx, dy) world units (drag-move, arrow nudges)."""
        pids = [p for p in pids if p in self._paths]
        if not pids:
            return
        if record:
            self.checkpoint("Move")
        for pid in pids:
            translate_path(self._paths[pid], dx, dy)
        self.modified = True
        if regenerate:
            self.paths_changed(pids)

    def transform_paths(self, pids, m: Affine, label: str = "Transform",
                        record: bool = True, regenerate: bool = True) -> None:
        """Apply a world-space affine map to paths (scale/rotate/skew/mirror/nest)."""
        pids = [p for p in pids if p in self._paths]
        if not pids:
            return
        if record:
            self.checkpoint(label)
        for pid in pids:
            transform_path(self._paths[pid], m)
        self.modified = True
        if regenerate:
            self.paths_changed(pids)

    def _selection_center(self, pids):
        b = self.bounds(pids)
        if b is None:
            return (0.0, 0.0)
        return ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)

    def scale_selected(self, sx: float, sy: float) -> None:
        """Scale the selection about its bbox center (``sx``/``sy`` are factors)."""
        ids = self.selected_ids()
        self.transform_paths(ids, Affine.scaling(sx, sy, self._selection_center(ids)), "Scale")

    def rotate_selected(self, degrees: float) -> None:
        """Rotate the selection counter-clockwise about its bbox center."""
        ids = self.selected_ids()
        self.transform_paths(ids, Affine.rotation(degrees, self._selection_center(ids)), "Rotate")

    def skew_selected(self, sx: float, sy: float) -> None:
        """Skew the selection about its bbox center (fractions, 0.1 = 10 %)."""
        ids = self.selected_ids()
        self.transform_paths(ids, Affine.skew(sx, sy, self._selection_center(ids)), "Skew")

    def mirror_selected(self, horizontal: bool = True) -> None:
        ids = self.selected_ids()
        self.transform_paths(ids, Affine.mirror(horizontal, self._selection_center(ids)), "Mirror")

    def zero_selected(self) -> None:
        """Move the selection so its bbox lower-left sits on the origin (AS3 zeroSelected)."""
        ids = self.selected_ids() or list(self._order)
        b = self.bounds(ids)
        if b is None:
            return
        self.move_paths(ids, -b[0], -b[1])
        self.checkpoint_label("Move to origin")

    def checkpoint_label(self, label: str) -> None:
        """Rename the most recent undo entry (for compound operations)."""
        if self._undo:
            self._undo[-1] = (label, self._undo[-1][1])

    def delete_selected(self) -> None:
        ids = self.selected_ids()
        if not ids:
            return
        self.checkpoint("Delete")
        for pid in ids:
            self.remove_path(pid)

    def copy_selected(self) -> int:
        """Copy the selection to the document clipboard; returns the count."""
        self.clipboard = [clone_path(self._paths[i]) for i in self.selected_ids()]
        return len(self.clipboard)

    def cut_selected(self) -> int:
        n = self.copy_selected()
        if n:
            self.delete_selected()
            self.checkpoint_label("Cut")
        return n

    def paste(self, at=None, offset=None) -> list[int]:
        """Paste clipboard copies (selected afterwards).

        ``at``: world point where the clipboard bbox center should land
        (AS3 pastes at the mouse).  ``offset``: plain (dx, dy) shift instead.
        With neither, pastes shifted by one grid step so copies are visible.
        """
        if not self.clipboard:
            return []
        copies = [clone_path(p) for p in self.clipboard]
        if at is not None:
            boxes = [p.bounds(self.tolerance) for p in copies]
            boxes = [b for b in boxes if b]
            if boxes:
                cx = (min(b[0] for b in boxes) + max(b[2] for b in boxes)) / 2
                cy = (min(b[1] for b in boxes) + max(b[3] for b in boxes)) / 2
                offset = (at[0] - cx, at[1] - cy)
        if offset is None:
            g = self.unit_profile.grid / 4
            offset = (g, -g)
        for p in copies:
            translate_path(p, offset[0], offset[1])
        return self.add_paths(copies, label="Paste")

    def duplicate_selected(self) -> list[int]:
        saved = self.clipboard
        self.copy_selected()
        ids = self.paste()
        self.clipboard = saved
        self.checkpoint_label("Duplicate")
        return ids

    def separate_selected(self) -> list[int]:
        """Split each selected path into its continuous sub-paths (AS3 separate)."""
        from .geometry.edit import separate
        ids = self.selected_ids()
        if not ids:
            return []
        self.checkpoint("Separate")
        new_ids: list[int] = []
        for pid in ids:
            parts = separate(self._paths[pid])
            if len(parts) <= 1:
                new_ids.append(pid)
                continue
            self.remove_path(pid)
            new_ids.extend(self.add_path(p) for p in parts)
        self.selection = set(new_ids)
        return new_ids

    def reverse_selected(self) -> None:
        from .geometry.edit import reverse_path
        ids = self.selected_ids()
        if not ids:
            return
        self.checkpoint("Reverse direction")
        for pid in ids:
            self._paths[pid] = reverse_path(self._paths[pid])
        self.paths_changed(ids)

    def set_nest_boundary(self, pid: int | None) -> None:
        self.nest_boundary_id = pid

    # -- toolpaths ---------------------------------------------------------
    def next_toolpath_name(self, op: str) -> str:
        label = {"follow": "follow path"}.get(op, op)
        return f"{label} {len(self.toolpaths) + 1}"

    def _check_unit(self, params: CutParams) -> None:
        if params.unit != self.unit:
            raise ValueError(f"cut parameters are in {params.unit!r} but the document is in "
                             f"{self.unit!r}; use units.convert_params")

    def generate(self, op: str, params: CutParams, target_ids,
                 record: bool = True) -> Toolpath:
        """Create a toolpath over ``target_ids``.

        With ``prefs.separate_toolpaths`` on, the targets are split into one
        toolpath per outer boundary (AS3 ``CutObject.group``) and the first is
        returned; all are appended to :attr:`toolpaths`.
        """
        if op not in _OPS:
            raise ValueError(f"unknown operation {op!r}")
        self._check_unit(params)
        if record:
            self.checkpoint(f"Create {op}")
        target_ids = [i for i in target_ids if i in self._paths]
        groups = [list(target_ids)]
        if self.prefs.separate_toolpaths and op in ("profile", "pocket") and len(target_ids) > 1:
            from .cam.grouping import group_paths
            idx_groups = group_paths([self._paths[i] for i in target_ids], self.tolerance)
            groups = [[target_ids[k] for k in g] for g in idx_groups] or groups
        created: list[Toolpath] = []
        for n, g in enumerate(groups):
            self._next_tid += 1
            p = params if len(groups) == 1 else dc_replace(params, name=f"{params.name}-{n}")
            tp = Toolpath(id=self._next_tid, op=op, params=p,
                          target_ids=list(g), name=p.name or op)
            self.regenerate(tp)
            self.toolpaths.append(tp)
            created.append(tp)
        self.modified = True
        return created[0]

    def generate_for_selection(self, op: str, params: CutParams) -> Toolpath:
        """Create a toolpath for the currently selected paths (per the feature request)."""
        return self.generate(op, params, self.selected_ids())

    def regenerate(self, tp: Toolpath) -> Toolpath:
        paths = [self._paths[i] for i in tp.target_ids if i in self._paths]
        if not paths:
            tp.result = None
            return tp
        fn = _OPS[tp.op]
        tp.result = fn(paths, tp.params, tolerance=self.tolerance)
        if self.prefs.arc_fitting and tp.result is not None and tp.op != "drill":
            from .cam.arcfit import fit_arcs
            fit_arcs(tp.result, self.tolerance)
        self._apply_tabs(tp)
        return tp

    def regenerate_all(self, only_active: bool = False) -> None:
        """AS3 "calculate all" / "calculate selected"."""
        for tp in self.toolpaths:
            if not only_active or tp.active:
                self.regenerate(tp)

    def update_toolpath(self, tp: Toolpath, *, op: str | None = None,
                        params: CutParams | None = None,
                        target_ids=None, record: bool = True) -> Toolpath:
        if params is not None:
            self._check_unit(params)
        if record:
            self.checkpoint("Edit toolpath")
        if op is not None:
            tp.op = op
        if params is not None:
            old_diameter = tp.params.tooldiameter
            tp.params = params
            self._keep_tab_material(tp, old_diameter)
            tp.name = params.name or tp.op
        if target_ids is not None:
            tp.target_ids = list(target_ids)
        self.modified = True
        return self.regenerate(tp)

    def batch_update(self, tps, **fields) -> None:
        """Set the given CutParams fields on several toolpaths (AS3 batch edit)."""
        tps = list(tps)
        if not tps:
            return
        self.checkpoint("Batch edit")
        for tp in tps:
            valid = {k: v for k, v in fields.items() if hasattr(tp.params, k)}
            old_diameter = tp.params.tooldiameter
            tp.params = dc_replace(tp.params, **valid)
            self._keep_tab_material(tp, old_diameter)
            self.regenerate(tp)
        self.modified = True

    def delete_toolpath(self, tp: Toolpath, record: bool = True) -> None:
        if record:
            self.checkpoint("Delete toolpath")
        self.toolpaths = [t for t in self.toolpaths if t is not tp]
        self.modified = True

    def move_toolpath(self, tp: Toolpath, delta: int) -> None:
        """Reorder (G-code is emitted in list order)."""
        i = self.toolpaths.index(tp)
        j = max(0, min(len(self.toolpaths) - 1, i + delta))
        if i == j:
            return
        self.checkpoint("Reorder toolpaths")
        self.toolpaths.insert(j, self.toolpaths.pop(i))

    def set_visible(self, tp: Toolpath, visible: bool) -> None:
        tp.visible = visible

    def get_toolpath(self, tid: int) -> Toolpath | None:
        for tp in self.toolpaths:
            if tp.id == tid:
                return tp
        return None

    # -- tabs ----------------------------------------------------------------
    def _apply_tabs(self, tp: Toolpath) -> None:
        """Attach ``tp.tabs`` specs to the loops of ``tp.result`` as cam ``Tab``s.

        Specs whose loop index no longer exists (geometry changed) are dropped.
        """
        if tp.result is None or tp.op != "profile":
            return
        from .cam.loops import Tab
        loops = tp.result.rootpath.get_children()
        for loop in loops:
            loop.tabs = []
        kept: dict[int, list[TabSpec]] = {}
        for idx, specs in tp.tabs.items():
            if 0 <= idx < len(loops) and specs:
                kept[idx] = specs
                loops[idx].tabs = [Tab(location=s.location, tabwidth=s.width,
                                       tabheight=s.height,
                                       diameter=tp.params.tooldiameter)
                                   for s in sorted(specs, key=lambda s: s.location)]
        tp.tabs = kept

    def add_tabs(self, tps, spacing: float, width: float, height: float) -> int:
        """Space tabs along every loop of the given profile toolpaths.

        ``width`` is the material left standing.  The cutter also clears its
        radius at both ends of a tab, so the stored :class:`TabSpec` (tool
        travel) is one tool diameter wider.

        Places ``floor(length/spacing)`` tabs at ``i*spacing`` (as the original
        ``CutPath.addTabs``), but at least two per loop, evenly spread, and
        never so close that nothing is cut between them.  Loops too short for
        two get one, or none if even that would leave no cut.  Overlaps with
        existing tabs are merged.  Returns the number of tabs added.
        """
        from .cam.tabs import loop_length
        tps = [tp for tp in tps if tp.op == "profile" and tp.result is not None]
        if not tps or spacing <= 0:
            return 0
        self.checkpoint("Add tabs")
        count = 0
        for tp in tps:
            diameter = tp.params.tooldiameter
            travel = width + diameter
            pitch = max(spacing, travel + diameter)     # leaves a cut between tabs
            for idx, loop in enumerate(tp.result.rootpath.get_children()):
                length = loop_length(loop)
                n, step = int(length // pitch), pitch
                if n < 2:
                    n = min(2, int(length // (travel + diameter)))
                    step = length / max(n, 1)
                if n == 0:
                    continue
                new = [TabSpec(i * step, travel, height) for i in range(n)]
                tp.tabs[idx] = merge_tabs(tp.tabs.get(idx, []) + new, length)
                count += n
            self._apply_tabs(tp)
        self.modified = True
        return count

    @staticmethod
    def _keep_tab_material(tp: Toolpath, old_diameter: float) -> None:
        """After a tool change, resize tabs so the material they leave is unchanged."""
        delta = tp.params.tooldiameter - old_diameter
        if delta:
            tp.tabs = {i: merge_tabs([TabSpec(max(0.0, s.location - delta / 2),
                                              s.width + delta, s.height)
                                      for s in specs if s.width + delta > 0], math.inf)
                       for i, specs in tp.tabs.items()}

    def set_tabs(self, tp: Toolpath, loop_index: int, specs: list[TabSpec],
                 record: bool = True) -> None:
        """Replace the tabs on one loop (interactive tab dragging / deletion)."""
        if record:
            self.checkpoint("Edit tabs")
        tp.tabs[loop_index] = list(specs)
        self._apply_tabs(tp)
        self.modified = True

    def clear_tabs(self, tps) -> None:
        tps = list(tps)
        if not tps:
            return
        self.checkpoint("Remove tabs")
        for tp in tps:
            tp.tabs = {}
            self._apply_tabs(tp)

    # -- unit switching ----------------------------------------------------
    def set_unit(self, new_unit: str, record: bool = False) -> None:
        if new_unit == self.unit:
            return
        if new_unit not in ("in", "mm"):
            raise ValueError(f"unit must be 'in' or 'mm', got {new_unit!r}")
        if record:
            self.checkpoint("Change unit")
        f = conversion_factor(self.unit, new_unit)
        for p in self._paths.values():
            scale_path(p, f)
        self.unit = new_unit
        # a custom tolerance is a length; precision is reset to the unit default
        if self.prefs.tolerance:
            self.prefs.tolerance *= f
        self.prefs.precision = None
        if self.prefs.background:
            bg = dict(self.prefs.background)
            bg["px_per_unit"] = bg.get("px_per_unit", 96.0) / f
            ox, oy = bg.get("origin", (0.0, 0.0))
            bg["origin"] = (ox * f, oy * f)
            self.prefs.background = bg
        for p in self.clipboard:
            scale_path(p, f)
        for tp in self.toolpaths:
            tp.params = convert_params(tp.params, new_unit)
            tp.tabs = {i: [TabSpec(s.location * f, s.width * f, s.height * f) for s in specs]
                       for i, specs in tp.tabs.items()}
            self.regenerate(tp)
        self.modified = True

    # -- output ------------------------------------------------------------
    def gcode_config(self) -> GcodeConfig:
        return GcodeConfig(unit=self.unit, precision=self.precision, tolerance=self.tolerance)

    def to_gcode(self, toolpaths=None) -> str | None:
        """G-code for ``toolpaths`` (default: every visible toolpath), in list order."""
        if toolpaths is None:
            toolpaths = [tp for tp in self.toolpaths if tp.visible]
        cuts = [tp.result for tp in toolpaths
                if tp.result is not None and tp.result.processed]
        if not cuts:
            return None
        return process(cuts, self.gcode_config())
