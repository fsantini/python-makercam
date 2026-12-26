# SnakeKAM Python port — module contracts

This document is the **frozen interface** every module builds against. The
backbone (`geometry`, `cam.params`, `cam.loops`, `postprocess`) is implemented
and tested; do not change its shapes without updating this file and the tests.

## 1. Coordinate frame (get this wrong and nothing crashes)

- **Internal frame is Y-up (mathematical).** Points are `Vec2(x, y)`.
- The **only** places a Y flip happens:
  - **SVG import** — SVG is Y-down; negate Y as paths are read in.
  - **Qt view** — negate Y (or invert the view transform) when rendering.
- **CAM and G-code read the internal Y-up frame directly.** Do not introduce
  another convention.
- **World transform** (local → document): `world(p) = (p.x + docx, p.y - docy)`.
  This is `Path.world()` and is exactly what the post-processor applies.

## 2. Units (explicit: inches or millimetres)

- The document works natively in **one unit**, `"in"` or `"mm"` — never `"cm"`
  (the AS3 cm model is intentionally dropped). All geometry AND parameters are
  in that unit; the post-processor emits them **verbatim** (rounded to
  `precision`) and only picks the header word: `G20` (in) / `G21` (mm). There is
  **no** cm→mm ×10 scaling anymore.
- `snakekam/units.py` is the single source of truth for unit-relative constants
  via `UnitProfile`: linearization `tolerance`, G-code `precision`, canvas
  `grid`, and pyclipper `clipper_scale`. Never hardcode the inch-scale `0.001`
  tolerance in mm mode — get it from `Document.unit_profile`.
- **The unit is never implied.** `Document(unit)`, `CutParams(unit=...)` and
  `GcodeConfig(unit)` require it, `CutParams` sizes have no defaults, and
  geometry/CAM functions require a tolerance. `Document.generate` and
  `update_toolpath` raise `ValueError` for params in another unit.
- **`snakekam/defaults.py` holds every default size and rate**, mm and inch side
  by side (`default(name, unit)`); `cam.params.default_params(op, unit)` builds
  new-toolpath parameters from it. Don't put unit-dependent defaults in dialogs.
  A test checks that both columns are physically similar.
- **SVG import yields inches** (`px ÷ dpi`); default **dpi = 96** (`load_svg`,
  CLI `--dpi`, import dialog). A `Document` reconciles imported paths to its
  active unit on add (`add_svg_paths` → inches→unit). Do the conversion there,
  not in the importer.
- **Unit switching** (`Document.set_unit`) rescales all geometry and every
  toolpath's params (via `units.convert_params(params, to_unit)`) so physical size is preserved,
  then regenerates toolpaths. `stepover` is a fraction and is not scaled.
- These are deliberate product departures from AS3 (72 `importres`, `cm`) — see
  the fidelity caveats in README. The `"in"` post-processor output is unchanged
  and still pinned by the golden test.

## 3. Geometry API (implemented — `snakekam.geometry`)

- `Vec2`, `get_angle(v1, v2)` (signed, `atan2(cross, dot)`).
- `Segment` subclasses: `Line`, `QuadBezier(p1,p2,c1)`,
  `CubicBezier(p1,p2,c1,c2)`, `CircularArc(p1,p2,center,radius)`.
  - **`CircularArc.radius` sign encodes winding** — the post-processor keys on
    it for G2/G3. Never drop the sign.
  - `seg.linearize(tolerance) -> list[Line]` (faithful de Casteljau + Willcocks).
- `Path(segments, docx, docy, closed)`:
  - `flatten(tol) -> list[Line]` (drops degenerate segments, like `Path.linearize`).
  - `to_points(tol, world=False) -> list[Vec2]` — polyline for pyclipper/shapely.
  - `bounds(tol)`, `world(p)`.

## 4. CAM → PostProcessor interface (implemented — `snakekam.cam.loops`)

CAM operations return a **`CutResult`**. The post-processor consumes only this.

- `CutResult(kind, name, docx, docy, tooldiameter, safetyheight, stocksurface,
  targetdepth, stepdown, feedrate, plungerate, rootpath: Loop, dlist, processed)`
  - `kind ∈ {"profile","pocket","follow","drill"}`.
  - For `"drill"`, fill `dlist: list[Vec2]` (local coords); `rootpath` unused.
- `Loop(seglist, pocketdepth, tabs, children, parent)`:
  - `seglist` holds `geometry.Line` / `geometry.CircularArc` in **local** coords.
  - `rootpath` is a container `Loop`; its **descendants** are the real loops.
  - `get_children()` = **post-order DFS** (deepest first), container excluded —
    this exact order is what the post-processor iterates.
  - `pocketdepth`: containment depth (0 = outer boundary, increasing inward).
    The pocket post-processor uses `pocketdepth` diffs + `parent` identity to
    decide plunge vs. linear transitions — set both correctly.
  - `tabs`: `Tab.p1/p2` must be the **same Vec2 objects** used as segment
    endpoints (identity match in the post-processor).

## 5. pyclipper offset ↔ winding (the CAM correctness trap)

- Profile `outside` (True/False) and climb/conventional `dir` (1=CCW, 2=CW)
  depend on polygon orientation, and **pyclipper's offset delta sign flips with
  winding**. Provide an explicit, unit-tested `orientation → offset-sign` map.
- Tool offset distance is `tooldiameter/2 (+ roughingclearance)` in document
  units; pyclipper works in scaled integers — pick a scale ≥ `10**precision`.
- **`ArcTolerance` must be set relative to the scale.** pyclipper's ArcTolerance
  is in scaled-integer units; its default (0.25 scaled units) facets a single
  rounded corner into hundreds of micro-segments. Set it to
  `unit_tolerance * scale` so round-join deviation ≈ the linearization
  tolerance. Guarded by `test_rectangle_profile_is_not_over_faceted`.

## 5b. Document model (implemented — `snakekam.document`)

`Document(unit, import_dpi)` is the shared, GUI-free project model used by both
the CLI and the GUI. It owns:
- **paths** with stable integer ids + a `selection: set[int]`
  (`add_path`/`add_svg_paths`/`load_svg`, `items()`, `select`, `selected_ids`,
  `remove_path` — which **cascade-deletes** toolpaths left with no target).
- **toolpaths**: `Toolpath(id, op, params, target_ids, name, visible, result)`.
  `generate(op, params, ids)`, `generate_for_selection(op, params)`,
  `update_toolpath(...)`, `delete_toolpath`, `set_visible`, `regenerate`.
  Ops are always run with `unit_profile.tolerance`.
- **unit switch** `set_unit`, and **output** `to_gcode()` (visible processed
  toolpaths only) / `gcode_config()`.
The GUI should drive all path/toolpath/unit state through a `Document` — do not
keep a parallel copy of paths or cuts in the widgets.

## 5c. Movement preview (implemented — `snakekam.postprocess.simulate`)

`parse_moves(gcode) -> Program` turns emitted G-code back into `Move`s
(`kind ∈ {rapid, feed, cw, ccw}`, `start`/`end` xyz, arc `center`, `feed`,
`tool` = last T number). Modal G0/G1/G2/G3, G90/G91, XY arcs by I/J or R, mixed
units (converted to `Program.unit`). Input it can't represent is listed in
`Program.warnings`, never silently misdrawn. Feed the tool-movement animation
from this; distinguish `is_travel` (rapid) from cutting.

`app.simulation.Simulation(program)` indexes the moves by arc length and machine
time (`total_length`, `total_time` in seconds, `time_at(distance)`,
`distance_at(time)`). Playback at 1x is real machine time: programmed feed for
cuts/plunges, `RAPID_MM_PER_MIN` for G0 (converted using `Program.unit`).
`vertices()` gives the path as line segments (x, y, z, distance, is_rapid).

`app.viewer.GcodeViewer` is a separate top-level window (3D view
`app.view3d.ToolpathView3D` + transport bar) that knows only G-code text, not the
Document, so it also runs standalone (`snakekam-viewer`). The main window
creates it on demand as `MainWindow.viewer` and, while it is open, pushes new
G-code after document changes (`show_gcode` / `update_gcode`, with a T number →
diameter map numbered as the post-processor does).


## 5d. Editing core, undo, tabs, preferences (implemented — milestone 3)

- **Affine transforms** (`geometry.transform`): `Affine(a,b,c,d,e,f)` acts on
  **world** Y-up coords (`translation`, `scaling(sx,sy,origin)`,
  `rotation(deg CCW, origin)`, `skew(sx,sy,origin)`, `mirror`, `.then()`).
  `transform_path(path, m)` bakes `docx/docy` into the points (both reset to
  0); arcs stay `CircularArc` under similarity maps (mirror flips the radius
  sign), become cubics otherwise. `translate_path` is the cheap docx/docy move.
- **Structural edits** (`geometry.edit`): `separate`, `reverse_path`, `is_closed`.
- **Document mutations** each take `record=True` and push ONE undo snapshot
  (`checkpoint(label)`); interactive drags call `checkpoint()` once at
  drag-start, then mutate with `record=False, regenerate=False`, then call
  `paths_changed(ids)` on release. `undo()/redo()/can_undo()/undo_label()`.
  CutResults are shared (immutable) between snapshots — never mutate a
  result in place except via `_apply_tabs`.
- Editing API: `add_paths`, `replace_path`, `move_paths`, `transform_paths`,
  `scale/rotate/skew/mirror/zero/delete/separate/reverse_selected`,
  `copy_selected/cut_selected/paste(at=|offset=)/duplicate_selected`,
  `bounds(ids)`, `set_nest_boundary`.
- Toolpaths: `generate(op, params, ids)` (splits per boundary when
  `prefs.separate_toolpaths`, via `cam.grouping.group_paths`), `regenerate`
  (runs `cam.arcfit.fit_arcs` when `prefs.arc_fitting`, then re-attaches
  tabs), `regenerate_all(only_active)`, `batch_update(tps, **fields)`,
  `move_toolpath`, `Toolpath.active` (list selection), `to_gcode(toolpaths)`.
- **Tabs** live on the toolpath as specs: `Toolpath.tabs: {loop_index:
  [TabSpec(location, width, height)]}` where `loop_index` indexes
  `result.rootpath.get_children()` and `location` is arc length from the
  loop start. `_apply_tabs` turns them into `cam.loops.Tab`s on the loops;
  `postprocess.gcode._process_tabs` splits segments at tab boundaries.
  `TabSpec.width` is tool travel: the material left is one tool diameter less.
  API: `add_tabs(tps, spacing, width, height)` (here `width` is the material left), `set_tabs(tp, idx, specs)`,
  `clear_tabs(tps)`.
- **Preferences** (`Document.prefs`): `import_dpi`, `tolerance`/`precision`
  (None = unit default; read the effective values via `doc.tolerance` /
  `doc.precision`), `snap_to_grid`, `snap_local`, `separate_toolpaths`,
  `nest_bitmap_size`, `arc_fitting`.

## 6. What each agent delivers

- **SVG import** (`snakekam.io.svg_import`): `load_svg(path) -> list[Path]`,
  Y flipped, 72 px/in, beziers/arcs preserved as the matching segment types.
- **CAM ops** (`snakekam.cam.ops`): `profile(paths, params) -> CutResult`, plus
  `pocket`, `follow`, `drill`. Must pass a square→profile integration test whose
  G-code matches the post-processor's known-good output.
- **GUI/CLI** (`snakekam.app`, `snakekam.cli`): PySide6 `QGraphicsView` canvas
  (Y flip here only), tool palette, CAM parameter dialog, G-code export; and a
  headless `snakekam in.svg -o out.gcode` CLI.


## 5e. Tool library (implemented — `snakekam.toolbase`)

- `Tool(name, diameter, unit, feedrate, plungerate, stepover, stepdown,
  safetyheight, kind, flutes, notes, id)`; each tool keeps its own unit.
- `ToolLibrary.load()/save()` — JSON at `$SNAKEKAM_TOOLS` or
  `~/.config/snakekam/tools.json`; a missing file yields starter tools, a
  corrupt one raises `ValueError` (never silently overwritten).
- `apply_tool(params, tool)` **copies** the tool's values (in `params.unit`) into the
  toolpath's CutParams (sets `CutParams.tool_id`). Values are per-toolpath
  afterwards; editing a toolpath never modifies the library.

## 6b. GUI architecture (milestone 3)

- `app/theme.py` — the single source of colors (`current()` → `Theme`, chrome
  *and* canvas colors; `qcolor()` parses `#rrggbbaa`). `apply(app, "dark"|"light")`.
  Never hardcode colors in widgets/canvas; read them from `theme.current()`
  and re-read in `apply_theme()` when the theme switches.
- `app/icons.py` — `icon(name)` themed QIcons (see `icons.names()`).
- **Canvas** (`app/canvas.py`, `SnakeKamCanvas(QGraphicsView)`) holds a
  reference to the `Document`, renders it, and performs interactive edits
  **through the Document API** (checkpoint at gesture start, `record=False`
  while dragging, `paths_changed` on release). It never keeps its own copy of
  geometry. Public interface (the main window codes against exactly this):
  - Signals: `selectionChanged()` (doc.selection changed by the user),
    `documentEdited(str label)` (canvas mutated the doc), `cursorMoved(float x,
    float y)` (world), `zoomChanged(float px_per_unit)`, `toolChanged(str)`,
    `statusMessage(str)`.
  - `set_document(doc)`, `refresh()` (full re-render: paths, toolpaths,
    selection, nest boundary), `refresh_toolpaths()`, `refresh_selection()`.
  - Tools: `set_tool(name)` / `tool` with names `"select"`, `"node"`, `"pen"`,
    `"sketch"`, `"pan"`, `"tab"`; Space-drag and middle-drag pan in any tool;
    wheel zooms at the cursor.
  - View: `zoom_in()`, `zoom_out()`, `fit_view()`, `zoom()` (px per unit),
    `set_show_cut_width(bool)`, `set_show_toolpaths(bool)`,
    `set_grid_visible(bool)`, `set_highlighted_toolpath(tid | None)`,
    `mouse_world_pos() -> (x, y)`, `apply_theme()`.
  - Background tracing image: `set_background_image(filename | None,
    px_per_unit, opacity, origin=(0, 0))`, `background_image()` → dict | None.
- **Main window** (`app/main.py`) owns the `Document`, menus/toolbars/docks/
  dialogs and file handling; after any doc change it calls
  `canvas.refresh()` (or the narrower refresh) and updates panels, title
  (`*` when `doc.modified`) and undo/redo action state.

## 7. Validation

- `tests/test_postprocessor_golden.py` is the drift alarm — never regenerate it
  from the implementation.
- Add integration tests as modules land; keep the whole suite green.
