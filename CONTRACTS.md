# MakerCAM Python port — module contracts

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
- `makercam/units.py` is the single source of truth for unit-relative constants
  via `UnitProfile`: linearization `tolerance`, G-code `precision`, canvas
  `grid`, and pyclipper `clipper_scale`. Never hardcode the inch-scale `0.001`
  tolerance in mm mode — get it from `Document.unit_profile`.
- **SVG import yields inches** (`px ÷ dpi`); default **dpi = 96** (`load_svg`,
  CLI `--dpi`, import dialog). A `Document` reconciles imported paths to its
  active unit on add (`add_svg_paths` → inches→unit). Do the conversion there,
  not in the importer.
- **Unit switching** (`Document.set_unit`) rescales all geometry and every
  toolpath's params (via `units.convert_params`) so physical size is preserved,
  then regenerates toolpaths. `stepover` is a fraction and is not scaled.
- These are deliberate product departures from AS3 (72 `importres`, `cm`) — see
  the fidelity caveats in README. The `"in"` post-processor output is unchanged
  and still pinned by the golden test.

## 3. Geometry API (implemented — `makercam.geometry`)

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

## 4. CAM → PostProcessor interface (implemented — `makercam.cam.loops`)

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

## 5b. Document model (implemented — `makercam.document`)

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

## 5c. Movement preview (implemented — `makercam.postprocess.simulate`)

`parse_moves(gcode) -> Program` turns emitted G-code back into `Move`s
(`kind ∈ {rapid, feed, cw, ccw}`, `start`/`end` xyz, arc `center`, `feed`).
Modal G0/G1/G2/G3, absolute XYZ, arc I/J relative to start. Feed the tool-
movement animation from this; distinguish `is_travel` (rapid) from cutting.

## 6. What each agent delivers

- **SVG import** (`makercam.io.svg_import`): `load_svg(path) -> list[Path]`,
  Y flipped, 72 px/in, beziers/arcs preserved as the matching segment types.
- **CAM ops** (`makercam.cam.ops`): `profile(paths, params) -> CutResult`, plus
  `pocket`, `follow`, `drill`. Must pass a square→profile integration test whose
  G-code matches the post-processor's known-good output.
- **GUI/CLI** (`makercam.app`, `makercam.cli`): PySide6 `QGraphicsView` canvas
  (Y flip here only), tool palette, CAM parameter dialog, G-code export; and a
  headless `makercam in.svg -o out.gcode` CLI.

## 7. Validation

- `tests/test_postprocessor_golden.py` is the drift alarm — never regenerate it
  from the implementation.
- Add integration tests as modules land; keep the whole suite green.
