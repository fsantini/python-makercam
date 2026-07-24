"""2D vector primitive and angle helper (port of flash.geom.Point usage).

Coordinate convention (see CONTRACTS.md): the internal frame is **Y-up**
(mathematical).  The Y flip to screen space happens only in the Qt view, and
the Y flip from SVG happens only on import.  CAM and G-code read this frame
directly.
"""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass
class Vec2:
    x: float = 0.0
    y: float = 0.0

    def clone(self) -> "Vec2":
        return Vec2(self.x, self.y)

    def __add__(self, o: "Vec2") -> "Vec2":
        return Vec2(self.x + o.x, self.y + o.y)

    def __sub__(self, o: "Vec2") -> "Vec2":
        return Vec2(self.x - o.x, self.y - o.y)

    def __mul__(self, s: float) -> "Vec2":
        return Vec2(self.x * s, self.y * s)

    def length(self) -> float:
        return math.hypot(self.x, self.y)

    def normalized(self, length: float = 1.0) -> "Vec2":
        """Return a copy scaled to ``length`` (AS3 Point.normalize, non-mutating)."""
        n = math.hypot(self.x, self.y)
        if n == 0:
            return Vec2(0.0, 0.0)
        s = length / n
        return Vec2(self.x * s, self.y * s)

    def as_tuple(self) -> tuple[float, float]:
        return (self.x, self.y)


def distance(a: Vec2, b: Vec2) -> float:
    return math.hypot(a.x - b.x, a.y - b.y)


def interpolate(a: Vec2, b: Vec2, t: float) -> Vec2:
    """Match flash Point.interpolate: t=0 -> b, t=1 -> a (note the direction)."""
    return Vec2(b.x + (a.x - b.x) * t, b.y + (a.y - b.y) * t)


def get_angle(v1: Vec2, v2: Vec2) -> float:
    """Signed angle from v1 to v2 in radians (port of Global.getAngle).

    Uses atan2(cross, dot) on the normalized vectors so that the sign encodes
    winding direction.  This is relied on by the G-code arc (G2/G3) logic.
    """
    a = v1.normalized(1.0)
    b = v2.normalized(1.0)
    cross = a.x * b.y - a.y * b.x
    dot = a.x * b.x + a.y * b.y
    return math.atan2(cross, dot)
