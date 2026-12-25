"""Pure (Qt-free) tool-movement simulation model.

Built on top of :mod:`makercam.postprocess.simulate`'s ``Program``/``Move``.
Precomputes cumulative arc length and machine time across the whole program
and answers "where is the tool at distance d along the program" and "how far
has it got after t seconds" — what the transport UI (play/pause/scrub) needs on
every tick, without knowing anything about Qt.

Machine time runs cutting moves at their programmed feed and rapids at
``RAPID_MM_PER_MIN`` (G0 carries no feed).  Acceleration is ignored.

Coordinates are in model (Y-up) space (CONTRACTS §1), which the 3D view draws
as is.
"""

from __future__ import annotations

import math
from bisect import bisect_right
from dataclasses import dataclass

import numpy as np

from ..postprocess.simulate import Program, Move, CW

# Assumed G0 speed; the real one is a machine setting that G-code doesn't state.
RAPID_MM_PER_MIN = 3000.0
MM_PER_INCH = 25.4
ARC_STEP = math.radians(5)      # drawn arc subdivision


@dataclass
class _Segment:
    move: Move
    length: float
    start_dist: float  # cumulative distance at the start of this move
    duration: float    # seconds
    start_time: float  # cumulative seconds at the start of this move


def _move_length(move: Move) -> float:
    if move.is_arc and move.center is not None:
        cx, cy = move.center
        sx, sy, _ = move.start
        r = math.hypot(sx - cx, sy - cy)
        sweep = _angular_sweep(move)
        return math.hypot(sweep * r, move.end[2] - move.start[2])   # helix if Z moves
    sx, sy, sz = move.start
    ex, ey, ez = move.end
    return math.sqrt((ex - sx) ** 2 + (ey - sy) ** 2 + (ez - sz) ** 2)


def _angular_sweep(move: Move) -> float:
    """Signed angular sweep (radians) from start to end, matching the move's
    winding as the machine executes it.

    In this **Y-up** frame (internal + G-code), counter-clockwise is increasing
    angle.  A G3 (CCW) sweep is therefore positive; a G2 (CW) sweep is negative.
    This must agree with the post-processor's ``_is_clockwise`` (it emits G2
    exactly when the arc's signed p1->p2 sweep is negative), otherwise the
    preview would animate emitted arcs backwards.

    Returns the *full directional* sweep — it keeps going the chosen direction
    even past 180 degrees, and returns a full turn (2*pi) rather than 0 when
    start and end coincide.
    """
    cx, cy = move.center
    sx, sy, _ = move.start
    ex, ey, _ = move.end
    theta0 = math.atan2(sy - cy, sx - cx)
    theta1 = math.atan2(ey - cy, ex - cx)

    if move.kind == CW:
        # clockwise -> decreasing angle -> negative sweep
        sweep = theta1 - theta0
        if sweep >= 0:
            sweep -= 2 * math.pi
    else:
        # ccw -> increasing angle -> positive sweep
        sweep = theta1 - theta0
        if sweep <= 0:
            sweep += 2 * math.pi

    return sweep


class Simulation:
    """Precomputed arc-length and machine-time index over a :class:`Program` of moves."""

    def __init__(self, program: Program):
        self.program = program
        self._segments: list[_Segment] = []
        rapid = RAPID_MM_PER_MIN / (MM_PER_INCH if program.unit == "in" else 1.0)
        dist = time = 0.0
        for move in program.moves:
            length = _move_length(move)
            # A cutting move without a usable feed would never finish: use rapid.
            rate = move.feed if not move.is_travel and move.feed and move.feed > 0 else rapid
            duration = length / rate * 60.0
            self._segments.append(_Segment(move, length, dist, duration, time))
            dist += length
            time += duration
        self.total_length = dist
        self.total_time = time
        self._start_dists = [s.start_dist for s in self._segments]
        self._start_times = [s.start_time for s in self._segments]

    @property
    def move_count(self) -> int:
        return len(self._segments)

    def time_at(self, distance: float) -> float:
        """Machine time (seconds) needed to reach arc-length ``distance``."""
        if not self._segments or distance <= 0:
            return 0.0
        if distance >= self.total_length:
            return self.total_time
        seg = self._find_segment(distance)
        if seg.length == 0:
            return seg.start_time
        return seg.start_time + (distance - seg.start_dist) / seg.length * seg.duration

    def distance_at(self, time: float) -> float:
        """Arc-length reached after ``time`` seconds of machine time."""
        if not self._segments or time <= 0:
            return 0.0
        if time >= self.total_time:
            return self.total_length
        seg = self._segments[bisect_right(self._start_times, time) - 1]
        if seg.duration == 0:
            return seg.start_dist
        return seg.start_dist + (time - seg.start_time) / seg.duration * seg.length

    def position_at(self, distance: float) -> tuple[float, float, float, str]:
        """Tool (x, y, z, kind) at arc-length ``distance`` along the program.

        Clamped to [0, total_length]. At or beyond the end, returns the
        exact last move's ``end`` (no interpolation float drift).
        """
        if not self._segments:
            return (0.0, 0.0, 0.0, "rapid")

        distance = max(0.0, min(distance, self.total_length))

        if distance >= self.total_length:
            last = self._segments[-1].move
            return (last.end[0], last.end[1], last.end[2], last.kind)

        seg = self._find_segment(distance)
        move = seg.move
        local = distance - seg.start_dist
        t = 0.0 if seg.length == 0 else local / seg.length

        if move.is_arc and move.center is not None:
            x, y, z = self._arc_point(move, t)
        else:
            sx, sy, sz = move.start
            ex, ey, ez = move.end
            x = sx + (ex - sx) * t
            y = sy + (ey - sy) * t
            z = sz + (ez - sz) * t

        return (x, y, z, move.kind)

    def _arc_point(self, move: Move, t: float) -> tuple[float, float, float]:
        cx, cy = move.center
        sx, sy, sz = move.start
        _ex, _ey, ez = move.end
        r = math.hypot(sx - cx, sy - cy)
        theta0 = math.atan2(sy - cy, sx - cx)
        sweep = _angular_sweep(move)
        theta = theta0 + sweep * t
        x = cx + r * math.cos(theta)
        y = cy + r * math.sin(theta)
        z = sz + (ez - sz) * t
        return (x, y, z)

    def _find_segment(self, distance: float) -> _Segment:
        return self._segments[max(0, bisect_right(self._start_dists, distance) - 1)]

    def move_at(self, distance: float) -> Move | None:
        """The move in progress at ``distance``."""
        return self._find_segment(max(0.0, distance)).move if self._segments else None

    def vertices(self) -> np.ndarray:
        """The path as line-segment vertex pairs for the 3D view: float32 rows
        ``(x, y, z, distance, is_rapid)``, arcs subdivided.
        """
        rows: list[tuple] = []
        for seg in self._segments:
            move = seg.move
            rapid = 1.0 if move.is_travel else 0.0
            d0 = seg.start_dist
            if move.is_arc and move.center is not None:
                n = max(2, math.ceil(abs(_angular_sweep(move)) / ARC_STEP))
                points = [move.start] + [self._arc_point(move, k / n) for k in range(1, n)] \
                    + [move.end]
            else:
                n = 1
                points = (move.start, move.end)
            for k in range(n):
                rows.append((*points[k], d0 + seg.length * k / n, rapid))
                rows.append((*points[k + 1], d0 + seg.length * (k + 1) / n, rapid))
        return np.array(rows, dtype=np.float32).reshape(-1, 5)
