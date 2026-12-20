"""Parse emitted G-code back into a list of tool moves for the movement preview.

Parsing the actual G-code (rather than re-deriving moves from the model) means
the preview shows exactly what the machine will do, and doubles as a validation
of the emitted program.  Coordinates stay in the document unit; ``G20``/``G21``
only set :attr:`Program.unit`.

Supported: modal motion G0/G1/G2/G3, absolute XYZ, arc centers via I/J
(relative to the move start), feed word F.  This handles the current all-G1
output and the G2/G3 arcs that milestone 2 will add — arc direction is read
straight from G2 (clockwise) / G3 (counter-clockwise), consistent with the
post-processor's winding convention.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_WORD = re.compile(r"([A-Za-z])\s*([-+]?[0-9]*\.?[0-9]+)")
_COMMENT = re.compile(r"\([^)]*\)")

RAPID = "rapid"   # G0
FEED = "feed"     # G1
CW = "cw"         # G2
CCW = "ccw"       # G3
_MOTION = {0: RAPID, 1: FEED, 2: CW, 3: CCW}


@dataclass
class Move:
    kind: str                       # RAPID | FEED | CW | CCW
    start: tuple[float, float, float]
    end: tuple[float, float, float]
    center: tuple[float, float] | None = None  # arcs only, absolute (x, y)
    feed: float | None = None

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


def parse_moves(gcode: str, start=(0.0, 0.0, 0.0)) -> Program:
    """Parse a G-code program into a :class:`Program` of tool moves."""
    x, y, z = start
    unit = "in"
    motion: str | None = None
    feed: float | None = None
    moves: list[Move] = []

    for raw in gcode.splitlines():
        line = _COMMENT.sub("", raw)
        if ";" in line:
            line = line.split(";", 1)[0]
        words = _WORD.findall(line)
        if not words:
            continue

        nx, ny, nz = x, y, z
        i = j = None
        has_move_coord = False

        for letter, num in words:
            letter = letter.upper()
            val = float(num)
            if letter == "G":
                g = int(val)
                if g in _MOTION:
                    motion = _MOTION[g]
                elif g == 20:
                    unit = "in"
                elif g == 21:
                    unit = "mm"
                # other G codes (17/40/90/...) don't affect motion
            elif letter == "F":
                feed = val
            elif letter == "X":
                nx = val
                has_move_coord = True
            elif letter == "Y":
                ny = val
                has_move_coord = True
            elif letter == "Z":
                nz = val
                has_move_coord = True
            elif letter == "I":
                i = val
            elif letter == "J":
                j = val
            # M, T, R, etc. ignored for movement

        if has_move_coord and motion is not None:
            center = None
            if motion in (CW, CCW) and i is not None and j is not None:
                center = (x + i, y + j)
            moves.append(Move(
                kind=motion,
                start=(x, y, z),
                end=(nx, ny, nz),
                center=center,
                feed=feed if motion != RAPID else None,
            ))
            x, y, z = nx, ny, nz

    return Program(moves=moves, unit=unit)
