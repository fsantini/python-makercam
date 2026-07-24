# MakerCAM (Python)

A Python port of the [MakerCAM/PartKAM](../) Flash CAM application: import SVG
vector art, generate CNC **G-code** toolpaths (profile, pocket, follow-path,
drill), and preview/edit on an interactive canvas.

The original is ActionScript 3 for the Adobe Flash runtime (see the repo root).
This port keeps the geometry math and G-code output faithful to the original
while replacing the Flash canvas with **PySide6 (Qt)** and the hand-rolled
path-offset code with **pyclipper / shapely**.

## Status

Milestone 1 complete: SVG import → CAM → G-code + viewer + CLI.
Milestone 2 in progress: per-path toolpaths, in/mm units, toolpath management,
cut + tool-movement preview.

Implemented and tested:

- `makercam.geometry` — vectors, segments, faithful bezier/arc linearization.
- `makercam.cam` — cut params, the loop-tree interface, pyclipper offset ops.
- `makercam.postprocess` — the G-code generator (faithful port of
  `PostProcessor.as`, pinned by a hand-traced golden test) and `simulate`
  (G-code → tool-move list for the movement preview).
- `makercam.units` — the explicit in/mm unit model.
- `makercam.document` — the shared project model (paths, selection, toolpaths,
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

## Develop

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev,gui]"
pytest
```

## Use (once CAM + CLI land)

```bash
makercam design.svg -o design.gcode
```
