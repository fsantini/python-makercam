"""Path: an ordered list of segments plus a document position (port of Path.as).

Coordinate contract (see CONTRACTS.md):
  * Segment points are stored in **local, Y-up** coordinates.
  * ``docx`` / ``docy`` position the path in the document.
  * The **world** coordinate of a local point is ``(x + docx, y - docy)``.
    This exactly matches the AS3 post-processor (``p.x+docx``, ``p.y-docy``)
    and the renderer (screen negates world Y).  CAM and G-code both operate
    in this world frame; do not re-derive a different convention.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .vec import Vec2, distance
from .segments import Segment, Line


DEFAULT_TOLERANCE = 0.001  # Global.tolerance


@dataclass
class Path:
    segments: list[Segment] = field(default_factory=list)
    docx: float = 0.0
    docy: float = 0.0
    closed: bool = False

    def add_segment(self, seg: Segment) -> None:
        self.segments.append(seg)

    # -- coordinate helpers ------------------------------------------------
    def world(self, p: Vec2) -> Vec2:
        """Local point -> world coordinate (x+docx, y-docy)."""
        return Vec2(p.x + self.docx, p.y - self.docy)

    # -- flattening --------------------------------------------------------
    def flatten(self, tolerance: float = DEFAULT_TOLERANCE) -> list[Line]:
        """Flatten every segment to :class:`Line`s, dropping degenerate ones.

        Mirrors ``Path.linearize`` (circle=False): near-zero-length segments
        (within ``tolerance``) are dropped and the following segment is
        stretched back to keep the loop closed.
        """
        lines: list[Line] = []
        for seg in self.segments:
            for ln in seg.linearize(tolerance):
                if distance(ln.p1, ln.p2) <= tolerance:
                    # degenerate: skip, extend previous end onto this end
                    if lines:
                        lines[-1].p2 = ln.p2.clone()
                    continue
                lines.append(Line(ln.p1.clone(), ln.p2.clone()))
        return lines

    def to_points(self, tolerance: float = DEFAULT_TOLERANCE,
                  world: bool = False) -> list[Vec2]:
        """Flattened polyline as a point list (p1 of each line, plus final p2).

        With ``world=True`` the points are returned in world coordinates,
        ready for pyclipper / shapely.
        """
        lines = self.flatten(tolerance)
        if not lines:
            return []
        pts = [lines[0].p1.clone()]
        for ln in lines:
            pts.append(ln.p2.clone())
        if world:
            pts = [self.world(p) for p in pts]
        return pts

    # -- bounds ------------------------------------------------------------
    def bounds(self, tolerance: float = DEFAULT_TOLERANCE):
        """Axis-aligned world bounds as (minx, miny, maxx, maxy) or None."""
        pts = self.to_points(tolerance, world=True)
        if not pts:
            return None
        xs = [p.x for p in pts]
        ys = [p.y for p in pts]
        return (min(xs), min(ys), max(xs), max(ys))
