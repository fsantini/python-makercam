# CLAUDE.md

Guidance for Claude Code when working in this repository.

## What this is

SnakeKAM (Python): a PySide6 desktop CAM app that turns SVG/drawn vector art
into CNC G-code (profile, pocket, follow path, drill, tabs, nesting). It is a
port of the ActionScript 3 MakerCAM/PartKAM Flash app
(https://github.com/shapeoko/makercam, derived from
https://github.com/Jack000/PartKAM), which remains the behavioral reference.
Licensed LGPL-3.0-only.

## Start here

- `CONTRACTS.md` — frozen conventions and module interfaces (Y-up frame, units,
  loop tree → post-processor contract, Document API, GUI/canvas interface).
  Read it before changing geometry, CAM, Document or canvas code, and update it
  when an interface changes.
- `MANUAL.md` — the end-user manual.
- `README.md` — install/develop overview.

## Keep the manual up to date

**`MANUAL.md` must describe the app as it currently behaves.** Whenever a change
adds, removes or alters anything a user can see or do — a menu item, toolbar
button, shortcut, tool behavior, dialog field or default value, preference,
file format, G-code output, CLI option — update the matching section of
`MANUAL.md` (and the shortcut table in §19) in the same change. Verify
manual statements against the code rather than from memory.

## Develop and test

```bash
source venv/bin/activate
QT_QPA_PLATFORM=offscreen python -m pytest -q   # use the venv's python -m pytest
```

- `tests/test_postprocessor_golden.py` is a hand-traced drift alarm for the
  G-code output: never regenerate it from the implementation.
- GUI tests run offscreen; `tests/conftest.py` isolates QSettings and the tool
  library (`$SNAKEKAM_TOOLS`) and records message boxes.

## Conventions worth knowing

- Internal geometry is Y-up; the only Y flips are at SVG import and in the Qt
  view (`app/canvas.py`).
- All state lives in `snakekam/document.py` (`Document`); the GUI mutates it
  through its API so undo/redo works (`checkpoint` once per user action).
- Units are explicit: never assume mm or inches. Default sizes and rates live only in
  `snakekam/defaults.py`, with mm and inch values side by side.
- Colors come only from `app/theme.py`; icons from `app/icons.py`.
- G-code uses `\r\n` line endings and limited precision for GRBL/Mach
  compatibility — don't "simplify" these.
