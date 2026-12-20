"""Pure (Qt-free) tool-movement simulation model.

Built on top of :mod:`makercam.postprocess.simulate`'s ``Program``/``Move``.
Precomputes cumulative arc length across the whole program and answers
"where is the tool at distance d along the program" — the thing the transport
UI (play/pause/scrub) needs on every tick, without knowing anything about Qt.

Coordinates are in model (Y-up) space (CONTRACTS §1) — the canvas is
responsible for the one and only Y flip when it renders the marker/trail.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from ..postprocess.simulate import Program, Move, CW


@dataclass
class _Segment:
    move: Move
    length: float
    start_dist: float  # cumulative distance at the start of this move


def _move_length(move: Move) -> float:
    if move.is_arc and move.center is not None:
        cx, cy = move.center
        sx, sy, _ = move.start
        r = math.hypot(sx - cx, sy - cy)
        sweep = _angular_sweep(move)
        return abs(sweep) * r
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
    """Precomputed arc-length index over a :class:`Program` of moves."""

    def __init__(self, program: Program):
        self.program = program
        self._segments: list[_Segment] = []
        dist = 0.0
        for move in program.moves:
            length = _move_length(move)
            self._segments.append(_Segment(move=move, length=length, start_dist=dist))
            dist += length
        self.total_length = dist

    @property
    def move_count(self) -> int:
        return len(self._segments)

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
        # Linear scan is fine for the size of programs we expect; binary
        # search would be an easy upgrade if profiles get huge.
        for seg in self._segments:
            if distance < seg.start_dist + seg.length:
                return seg
        return self._segments[-1]

    def segments_up_to(self, distance: float):
        """Executed trail up to ``distance``: list of (p0, p1, kind) in model
        (x, y) coords, one entry per whole move fully covered plus a partial
        final entry for the move currently in progress.
        """
        if not self._segments or distance <= 0:
            return []

        distance = min(distance, self.total_length)
        out = []
        for seg in self._segments:
            move = seg.move
            if seg.start_dist >= distance:
                break
            end_dist = seg.start_dist + seg.length
            if distance >= end_dist:
                # whole move covered
                out.append(((move.start[0], move.start[1]), (move.end[0], move.end[1]), move.kind))
            else:
                # partial move: sample the endpoint at `distance`
                x, y, _z, _kind = self.position_at(distance)
                out.append(((move.start[0], move.start[1]), (x, y), move.kind))
        return out
