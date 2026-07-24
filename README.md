# MakerCAM (Python)

A Python port of the [MakerCAM/PartKAM](../) Flash CAM application: import SVG
vector art, generate CNC **G-code** toolpaths (profile, pocket, follow-path,
drill), and preview/edit on an interactive canvas.

The original is ActionScript 3 for the Adobe Flash runtime (see the repo root).
This port keeps the geometry math and G-code output faithful to the original
while replacing the Flash canvas with **PySide6 (Qt)** and the hand-rolled
path-offset code with **pyclipper / shapely**.

## Status

Milestone 1 (in progress): SVG import → CAM → G-code + read-only viewer.

Implemented and tested (the frozen backbone):

- `makercam.geometry` — vectors, segments, faithful bezier/arc linearization,
  paths.
- `makercam.cam` — cut parameters and the loop-tree interface.
- `makercam.postprocess` — the G-code generator (faithful port of
  `PostProcessor.as`), covered by a hand-traced golden test.

See **[CONTRACTS.md](CONTRACTS.md)** for the coordinate/unit conventions and
module interfaces.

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
