"""Headless CLI: SVG -> G-code.

Usage:
    makercam input.svg -o out.gcode --op profile --tool 3 --depth -5
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import replace

from .cam import GcodeConfig
from .cam.params import default_params
from .postprocess import process

_OPS = ("profile", "pocket", "follow", "drill")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="makercam",
        description="Convert an SVG file to CNC G-code toolpaths.",
    )
    parser.add_argument("input", help="input SVG file")
    parser.add_argument("-o", "--output", help="output G-code file (default: stdout)")
    parser.add_argument("--op", choices=list(_OPS), default=None,
                         help="CAM operation to run over all paths (default: profile). "
                              "Omit for a MakerCAM project file to emit its saved toolpaths")
    parser.add_argument("--list", action="store_true",
                         help="list the toolpaths stored in a project file and exit")
    # None = the app's default for the document unit (see cam.params.default_params)
    parser.add_argument("--tool", type=float, default=None,
                         help="tool diameter (default: 5 mm or 0.125 in)")
    parser.add_argument("--depth", type=float, default=None,
                         help="target depth, as a Z value (default: -10 mm or -0.76 in)")
    parser.add_argument("--stepdown", type=float, default=None,
                         help="depth per pass (default: 1.5 mm or 0.03125 in)")
    parser.add_argument("--stepover", type=float, default=0.4,
                         help="pocket stepover, fraction of tool diameter")
    parser.add_argument("--feed", type=float, default=None,
                         help="feed rate per minute (default: 1500 mm or 30 in)")
    parser.add_argument("--plunge", type=float, default=None,
                         help="plunge rate per minute (default: 800 mm or 10 in)")
    parser.add_argument("--safety", type=float, default=None,
                         help="safety height (default: 15 mm or 0.125 in)")
    parser.add_argument("--surface", type=float, default=0.0, help="stock surface Z")
    parser.add_argument("--unit", choices=["in", "mm"], default=None,
                         help="document/output unit (default: mm; a project keeps its own)")
    parser.add_argument("--dpi", type=float, default=96.0,
                         help="SVG import resolution in px per inch (default: 96)")
    parser.add_argument("--precision", type=int, default=None,
                         help="decimal precision of emitted numbers "
                              "(default: unit-appropriate — 4 for in, 3 for mm)")
    parser.add_argument("--inside", action="store_true",
                         help="profile: cut inside the outline (default: outside)")
    parser.add_argument("--dir", type=int, choices=[1, 2], default=1,
                         help="1=CCW (climb), 2=CW (conventional)")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    from .io.project import load_project

    try:
        doc = load_project(args.input, unit=args.unit, import_dpi=args.dpi)
    except OSError as exc:
        print(f"makercam: could not read '{args.input}': {exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # malformed XML etc.
        print(f"makercam: could not parse '{args.input}': {exc}", file=sys.stderr)
        return 1

    if args.list:
        if not doc.toolpaths:
            print("(no toolpaths)")
        for n, tp in enumerate(doc.toolpaths, 1):
            print(f"{n}\t{tp.op}\t{tp.name}\t{len(tp.target_ids)} path(s)\t"
                  f"{'visible' if tp.visible else 'hidden'}\t"
                  f"depth {tp.params.targetdepth:g} {doc.unit}")
        return 0

    if not doc.path_ids():
        print(f"makercam: no drawable paths found in '{args.input}'", file=sys.stderr)
        return 1

    use_saved = args.op is None and bool(doc.toolpaths)
    if args.unit and doc.unit != args.unit:
        doc.set_unit(args.unit)
    op = args.op or "profile"

    # options left out keep the app's defaults for the document unit
    given = {field: value for field, value in {
        "safetyheight": args.safety,
        "targetdepth": args.depth,
        "stepdown": args.stepdown,
        "feedrate": args.feed,
        "plungerate": args.plunge,
        "tooldiameter": args.tool,
    }.items() if value is not None}
    params = replace(default_params(op, doc.unit), stocksurface=args.surface,
                     stepover=args.stepover, outside=not args.inside, dir=args.dir, **given)

    # run the op over all imported paths (the GUI drives per-selection generation)
    if not use_saved:
        doc.toolpaths.clear()   # a stored project's cuts are replaced by the explicit CLI op
        doc.generate(op, params, doc.path_ids())

    if args.precision is not None:
        # honor an explicit override while keeping unit-appropriate defaults
        cfg = doc.gcode_config()
        gcode = process([tp.result for tp in doc.toolpaths if tp.result],
                        GcodeConfig(unit=cfg.unit, precision=args.precision,
                                    tolerance=cfg.tolerance))
    else:
        gcode = doc.to_gcode()

    if gcode is None:
        print("makercam: G-code generation produced no output", file=sys.stderr)
        return 1

    if args.output:
        with open(args.output, "w", newline="", encoding="utf-8") as f:
            f.write(gcode)
        print(f"makercam: wrote '{args.output}'", file=sys.stderr)
    else:
        sys.stdout.buffer.write(gcode.encode("utf-8"))
        print("makercam: wrote G-code to stdout", file=sys.stderr)

    return 0


if __name__ == "__main__":
    sys.exit(main())
