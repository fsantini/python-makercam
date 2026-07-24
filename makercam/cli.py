"""Headless CLI: SVG -> G-code.

Usage:
    makercam input.svg -o out.gcode --op profile --tool 0.25 --depth -0.1
"""

from __future__ import annotations

import argparse
import sys

from .io import load_svg
from .cam import CutParams, GcodeConfig, profile, pocket, follow, drill
from .postprocess import process


_OPS = {
    "profile": profile,
    "pocket": pocket,
    "follow": follow,
    "drill": drill,
}


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="makercam",
        description="Convert an SVG file to CNC G-code toolpaths.",
    )
    parser.add_argument("input", help="input SVG file")
    parser.add_argument("-o", "--output", help="output G-code file (default: stdout)")
    parser.add_argument("--op", choices=list(_OPS), default="profile",
                         help="CAM operation to run (default: profile)")
    parser.add_argument("--tool", type=float, default=0.125,
                         help="tool diameter (document units)")
    parser.add_argument("--depth", type=float, default=-0.1,
                         help="target depth (Z, verbatim)")
    parser.add_argument("--stepdown", type=float, default=0.05)
    parser.add_argument("--stepover", type=float, default=0.4,
                         help="pocket stepover, fraction of tool diameter")
    parser.add_argument("--feed", type=float, default=30.0, help="feed rate")
    parser.add_argument("--plunge", type=float, default=10.0, help="plunge rate")
    parser.add_argument("--safety", type=float, default=0.2, help="safety height")
    parser.add_argument("--surface", type=float, default=0.0, help="stock surface Z")
    parser.add_argument("--unit", choices=["in", "cm"], default="in",
                         help="output unit (default: in)")
    parser.add_argument("--precision", type=int, default=4,
                         help="decimal precision of emitted numbers")
    parser.add_argument("--inside", action="store_true",
                         help="profile: cut inside the outline (default: outside)")
    parser.add_argument("--dir", type=int, choices=[1, 2], default=1,
                         help="1=CCW (climb), 2=CW (conventional)")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    try:
        paths = load_svg(args.input)
    except OSError as exc:
        print(f"makercam: could not read '{args.input}': {exc}", file=sys.stderr)
        return 1

    if not paths:
        print(f"makercam: no drawable paths found in '{args.input}'", file=sys.stderr)
        return 1

    params = CutParams(
        safetyheight=args.safety,
        stocksurface=args.surface,
        targetdepth=args.depth,
        stepdown=args.stepdown,
        feedrate=args.feed,
        plungerate=args.plunge,
        stepover=args.stepover,
        tooldiameter=args.tool,
        outside=not args.inside,
        dir=args.dir,
        name=args.op,
    )

    op = _OPS[args.op]
    cut = op(paths, params)

    config = GcodeConfig(unit=args.unit, precision=args.precision)
    gcode = process([cut], config)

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
