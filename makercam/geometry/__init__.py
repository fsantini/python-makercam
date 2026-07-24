"""Geometry primitives: vectors, segments, paths, and faithful linearization.

This subpackage is a faithful port of the AS3 geometry classes
(``Segment``, ``QuadBezierSegment``, ``CubicBezierSegment``, ``CircularArc``,
``Path``).  The bezier flattening math and tolerances are reproduced exactly
because the CAM offset and the G-code output both depend on them.
"""

from .vec import Vec2, get_angle
from .segments import Segment, Line, QuadBezier, CubicBezier, CircularArc
from .path import Path

__all__ = [
    "Vec2",
    "get_angle",
    "Segment",
    "Line",
    "QuadBezier",
    "CubicBezier",
    "CircularArc",
    "Path",
]
