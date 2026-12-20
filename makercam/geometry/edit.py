"""Path editing helpers (port of Path.separate / reversePath / isClosed ...).

GUI-free structural operations on :class:`~makercam.geometry.path.Path`.
All functions return new objects and never mutate their inputs unless the
name says so.
"""

from __future__ import annotations

import copy

from .vec import Vec2, distance
from .segments import Segment, Line, QuadBezier, CubicBezier, CircularArc
from .path import Path

CONNECT_TOL = 1e-6


def _connected(a: Vec2, b: Vec2, tol: float = CONNECT_TOL) -> bool:
    return distance(a, b) <= tol


def reverse_segment(seg: Segment) -> Segment:
    return seg.reverse()


def reverse_path(path: Path) -> Path:
    """Same geometry traversed the other way (AS3 Path.reversePath)."""
    out = copy.deepcopy(path)
    out.segments = [s.reverse() for s in reversed(out.segments)]
    return out


def separate(path: Path, tol: float = CONNECT_TOL) -> list[Path]:
    """Split a path into its continuous runs (AS3 Path.separate).

    A run breaks wherever a segment does not start at the previous segment's
    end.  Each run keeps the doc offset; it is ``closed`` if it ends where it
    started.
    """
    runs: list[list[Segment]] = []
    for seg in path.segments:
        if runs and _connected(runs[-1][-1].p2, seg.p1, tol):
            runs[-1].append(seg)
        else:
            runs.append([seg])
    out: list[Path] = []
    for run in runs:
        segs = copy.deepcopy(run)
        closed = _connected(segs[0].p1, segs[-1].p2, tol) and (
            len(segs) > 1 or isinstance(segs[0], CircularArc))
        out.append(Path(segments=segs, docx=path.docx, docy=path.docy, closed=closed))
    return out


def is_closed(path: Path, tol: float = CONNECT_TOL) -> bool:
    """True if every run of the path is a closed loop."""
    if not path.segments:
        return False
    return all(p.closed for p in separate(path, tol))
