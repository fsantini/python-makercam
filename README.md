# SnakeKAM

SnakeKAM is a Python CAM program for CNC routers. It is a port of the Flash
application [MakerCAM](https://github.com/shapeoko/makercam), itself derived from
[PartKAM](https://github.com/Jack000/PartKAM), which the name pays tribute to.
Import SVG vector art, generate CNC **G-code** toolpaths (profile, pocket,
follow-path, drill), and preview/edit on an interactive canvas.

The original is ActionScript 3 for the Adobe Flash runtime (see the repo root).
This port keeps the geometry math and G-code output faithful to the original
while replacing the Flash canvas with **PySide6 (Qt)** and the hand-rolled
path-offset code with **pyclipper / shapely**.

## Status

Milestone 3 complete: feature parity with the Flash original (drawing tools,
shape insertion, edit/transform/undo, islands, tabs, G2/G3 arc fitting,
SnakeKAM-SVG project save/load, nesting, preferences, background image) plus a
modern dark/light UI and a local tool library.
Milestone 1: SVG import → CAM → G-code + viewer + CLI.
Milestone 2: per-path toolpaths, in/mm units, toolpath management,
cut + tool-movement preview.

Implemented and tested:

- `snakekam.geometry` — vectors, segments, faithful bezier/arc linearization.
- `snakekam.cam` — cut params, the loop-tree interface, pyclipper offset ops.
- `snakekam.postprocess` — the G-code generator (faithful port of
  `PostProcessor.as`, pinned by a hand-traced golden test) and `simulate`
  (G-code → tool-move list for the movement preview).
- `snakekam.units` — the explicit in/mm unit model.
- `snakekam.document` — the shared project model (paths, selection, toolpaths,
  unit switching); used by both the CLI and the GUI.

See **[CONTRACTS.md](CONTRACTS.md)** for the coordinate/unit conventions and
module interfaces.

### Intentional departures from the AS3 original

These are product choices, not port errors — the "faithful to `PostProcessor.as`"
claim covers the inch G-code path (still pinned by the golden test):

- **Units are inches or millimetres**, explicit. The AS3 `"cm"` model (store cm,
  multiply X/Y by 10 at output) is gone; mm is native and emitted verbatim.
- **SVG import defaults to 96 dpi** (modern CSS default), vs the AS3 `72`
  (`importres`). Configurable per import.

## Documentation

See the **[user manual](MANUAL.md)** for how to use the application.

## Develop

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"     # PySide6 is a regular dependency
pytest
```

## CLI

```bash
snakekam design.svg --op profile -o design.gcode   # plain SVG, one operation
snakekam project.svg -o project.gcode              # saved SnakeKAM project: its toolpaths
snakekam project.svg --list                        # list a project's toolpaths
```

## GUI (`snakekam-gui` / `python -m snakekam.app [file.svg]`)

PySide6 main window with a dark/light theme: tool palette (Select V, Node A, Pen P,
Sketch S, Pan H, Tabs T; zoom +/-/0), command bar (New/Open/Save, Undo/Redo, Insert
shapes, Profile/Pocket/Follow/Drill, Tabs, Nest, Tool library, **Export G-code**
Ctrl+E, Simulate, in/mm toggle, snap, cut width, theme) and docks for Toolpaths
(multi-select, eye toggle, edit/duplicate/reorder/delete), Properties (X/Y/W/H of the
selection, or document info + quick preferences).

Simulate opens a separate 3D window, which also runs on its own as a G-code
viewer: `snakekam-viewer [file.nc]` / `python -m snakekam.app.viewer [file.nc]`.
Menus cover all AS3 items (File/Edit/Insert/CAM/Nesting/View), plus Import SVG,
Open Recent, Save As (project SVG), export selection as SVG, background image.
CAM dialogs show only each operation's AS3 fields with AS3 defaults per unit.

**Tool library** (new): CAM → Tool library… edits a JSON library
(`~/.config/snakekam/tools.json`, override with `$SNAKEKAM_TOOLS`). Every CAM dialog has a
*Tool* combo that fills diameter, feed, plunge, stepover, stepdown and safety height;
values remain editable per toolpath ("• modified"), and "Save as new tool…" adds the
current values to the library.

## Authors

- **Francesco Santini** (<francesco.santini@gmail.com>) — SnakeKAM, the Python port
- **Claude** (Anthropic's AI model) — SnakeKAM, the Python port
- **Jack Qiao** — [PartKAM](https://github.com/Jack000/PartKAM), the original program

MakerCAM, the version this port follows, also includes contributions from its
community.

## License

LGPL-3.0-only, the same license as [PartKAM](https://github.com/Jack000/PartKAM)
by Jack Qiao, from which MakerCAM and this port are derived. See
[LICENSE](LICENSE) (LGPL v3), [COPYING](COPYING) (GPL v3, incorporated by the
LGPL) and [NOTICE](NOTICE) for attribution.
