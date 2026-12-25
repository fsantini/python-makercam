"""Parse emitted G-code back into a list of tool moves for the movement preview.

Parsing the actual G-code (rather than re-deriving moves from the model) means
the preview shows exactly what the machine will do, and doubles as a validation
of the emitted program.  Coordinates stay in the document unit; ``G20``/``G21``
only set :attr:`Program.unit`.

Supported: modal motion G0/G1/G2/G3, absolute and relative XYZ (G90/G91), arcs
in the XY plane via I/J (relative to the move start, or absolute after G90.1)
or R, feed word F, tool word T, unit changes.  Arc direction is read straight
from G2 (clockwise) / G3 (counter-clockwise), consistent with the
post-processor's winding convention.

The parser also reads files written by other programs (the G-code viewer), so
whatever it can't represent is reported in :attr:`Program.warnings` instead of
being drawn wrongly without notice.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

_WORD = re.compile(r"([A-Za-z])\s*([-+]?[0-9]*\.?[0-9]+)")
_COMMENT = re.compile(r"\([^)]*\)")

RAPID = "rapid"   # G0
FEED = "feed"     # G1
CW = "cw"         # G2
CCW = "ccw"       # G3
_MOTION = {0: RAPID, 1: FEED, 2: CW, 3: CCW}
_CANNED = {73, 74, 76, 81, 82, 83, 84, 85, 86, 87, 88, 89}
# Codes whose axis words are not a move to that position.
_NOT_A_MOVE = {10, 28, 30, 53, 92}


@dataclass
class Move:
    kind: str                       # RAPID | FEED | CW | CCW
    start: tuple[float, float, float]
    end: tuple[float, float, float]
    center: tuple[float, float] | None = None  # arcs only, absolute (x, y)
    feed: float | None = None
    tool: int | None = None         # last T word

    @property
    def is_travel(self) -> bool:
        return self.kind == RAPID

    @property
    def is_arc(self) -> bool:
        return self.kind in (CW, CCW)


@dataclass
class Program:
    moves: list[Move]
    unit: str = "in"
    warnings: list[str] = field(default_factory=list)

    def bounds(self):
        """(minx, miny, maxx, maxy) over all move endpoints, or None."""
        xs: list[float] = []
        ys: list[float] = []
        for m in self.moves:
            for (x, y, _z) in (m.start, m.end):
                xs.append(x)
                ys.append(y)
        if not xs:
            return None
        return (min(xs), min(ys), max(xs), max(ys))


def _center_from_radius(kind, x, y, nx, ny, r):
    """Arc center for the R format (negative R: the arc longer than 180 deg)."""
    dx, dy = nx - x, ny - y
    chord = math.hypot(dx, dy)
    if chord == 0 or r == 0:
        return None
    h = math.sqrt(max(0.0, r * r - chord * chord / 4))
    # the short CCW arc has its center to the left of the chord
    side = 1 if (kind == CCW) == (r > 0) else -1
    return ((x + nx) / 2 - side * h * dy / chord, (y + ny) / 2 + side * h * dx / chord)


def parse_moves(gcode: str, start=(0.0, 0.0, 0.0), default_unit: str = "in") -> Program:
    """Parse a G-code program into a :class:`Program` of tool moves.

    Coordinates are in the unit in force at the first move; ``default_unit``
    applies when the program doesn't state one.
    """
    x, y, z = start
    unit = default_unit         # unit of the returned coordinates
    current = default_unit      # unit in force at this line
    stated = False
    motion: str | None = None
    canned = relative = absolute_centers = False
    plane = 17
    feed: float | None = None
    tool: int | None = None
    moves: list[Move] = []
    warnings: list[str] = []

    def warn(text: str) -> None:
        if text not in warnings:
            warnings.append(text)

    for raw in gcode.splitlines():
        line = _COMMENT.sub("", raw)
        if ";" in line:
            line = line.split(";", 1)[0]
        if "#" in line or "[" in line:
            warn("Variables and expressions are not supported")
        words = [(letter.upper(), float(num)) for letter, num in _WORD.findall(line)]
        if not words:
            continue

        # G words first: G90/G91/G20/G21 apply to the whole line.
        is_move = True
        for letter, g in words:
            if letter == "M" and g in (97, 98):
                warn("Subprogram calls (M97/M98) are not followed")
            if letter != "G":
                continue
            if g in _MOTION:
                motion, canned = _MOTION[int(g)], False
            elif g in _CANNED:
                motion, canned = None, True
                warn("Canned drilling cycles (G73-G89) are not shown")
            elif g == 80:
                motion, canned = None, False
            elif g in (20, 21):
                current = "in" if g == 20 else "mm"
                stated = True
                if not moves:
                    if unit != current:
                        k = 1 / 25.4 if current == "in" else 25.4
                        x, y, z = x * k, y * k, z * k
                    unit = current
            elif g in (90, 91):
                relative = g == 91
            elif g in (90.1, 91.1):
                absolute_centers = g == 90.1
            elif g in (17, 18, 19):
                plane = int(g)
            elif g == 93:
                warn("Inverse-time feed (G93) is not supported: times are wrong")
            elif int(g) in _NOT_A_MOVE:
                is_move = False
                warn("Machine-coordinate and offset commands (G10, G28, G30, G53, G92) are ignored")

        scale = 1.0 if current == unit else (25.4 if current == "in" else 1 / 25.4)
        nx, ny, nz = x, y, z
        i = j = r = None
        has_move_coord = False
        for letter, val in words:
            val_scaled = val * scale
            if letter == "F":
                feed = val_scaled
            elif letter == "T":
                tool = int(val)
            elif letter == "X":
                nx = val_scaled + (x if relative else 0.0)
                has_move_coord = True
            elif letter == "Y":
                ny = val_scaled + (y if relative else 0.0)
                has_move_coord = True
            elif letter == "Z":
                nz = val_scaled + (z if relative else 0.0)
                has_move_coord = True
            elif letter == "I":
                i = val_scaled
            elif letter == "J":
                j = val_scaled
            elif letter == "R":
                r = val_scaled
            # M, S, N, etc. ignored for movement

        if not is_move:
            continue
        if canned:
            x, y = nx, ny       # the cycle ends above its hole
            continue
        is_arc = motion in (CW, CCW)
        has_center = i is not None or j is not None
        if motion is None or not (has_move_coord or (is_arc and has_center)):
            continue

        center = None
        if is_arc and plane == 17:
            if has_center:
                if absolute_centers:
                    center = (x if i is None else i, y if j is None else j)
                else:
                    center = (x + (i or 0.0), y + (j or 0.0))
            elif r is not None:
                center = _center_from_radius(motion, x, y, nx, ny, r)
        if is_arc and center is None:
            warn("Some arcs are drawn as straight lines "
                 "(outside the XY plane, or without a usable center)")
        moves.append(Move(
            kind=motion,
            start=(x, y, z),
            end=(nx, ny, nz),
            center=center,
            feed=feed if motion != RAPID else None,
            tool=tool,
        ))
        x, y, z = nx, ny, nz

    if moves and not stated:
        warn("No unit (G20/G21) in the file: assuming " +
             ("inches" if unit == "in" else "millimetres"))
    return Program(moves=moves, unit=unit, warnings=warnings)
