"""Affine helpers for paths (additive to the geometry package).

Used by unit switching (uniform scale about the origin) — it rescales every
segment's points and any curve-specific attributes so a shape keeps its
physical size when the document unit changes.
"""

from __future__ import annotations

from .vec import Vec2
from .segments import Segment, QuadBezier, CubicBezier, CircularArc
from .path import Path


def _scale_vec(v: Vec2, factor: float) -> None:
    v.x *= factor
    v.y *= factor


def scale_segment(seg: Segment, factor: float) -> None:
    """Scale a segment in place about the origin (handles all segment types)."""
    _scale_vec(seg.p1, factor)
    _scale_vec(seg.p2, factor)
    if isinstance(seg, QuadBezier):
        _scale_vec(seg.c1, factor)
    elif isinstance(seg, CubicBezier):
        _scale_vec(seg.c1, factor)
        _scale_vec(seg.c2, factor)
    elif isinstance(seg, CircularArc):
        _scale_vec(seg.center, factor)
        seg.radius *= factor  # sign (winding) preserved since factor > 0


def scale_path(path: Path, factor: float) -> None:
    """Scale a path in place: geometry and its document offset."""
    for seg in path.segments:
        scale_segment(seg, factor)
    path.docx *= factor
    path.docy *= factor


# ---------------------------------------------------------------------------
# General affine transforms (port of Path.matrixTransform / SceneGraph
# applyMatrixLocal).  Matrices act on WORLD coordinates (Y-up); callers never
# need to think about docx/docy — `transform_path` bakes the doc offset into
# the segment points and resets docx/docy to 0.
# ---------------------------------------------------------------------------

import copy
import math
from dataclasses import dataclass

from .vec import Vec2 as _Vec2


@dataclass(frozen=True)
class Affine:
    """2D affine map ``(x, y) -> (a*x + c*y + e, b*x + d*y + f)`` (Flash Matrix layout)."""

    a: float = 1.0
    b: float = 0.0
    c: float = 0.0
    d: float = 1.0
    e: float = 0.0
    f: float = 0.0

    # -- constructors ---------------------------------------------------------
    @staticmethod
    def identity() -> "Affine":
        return Affine()

    @staticmethod
    def translation(dx: float, dy: float) -> "Affine":
        return Affine(e=dx, f=dy)

    @staticmethod
    def scaling(sx: float, sy: float | None = None, origin=(0.0, 0.0)) -> "Affine":
        sy = sx if sy is None else sy
        ox, oy = origin
        return Affine(a=sx, d=sy, e=ox - sx * ox, f=oy - sy * oy)

    @staticmethod
    def rotation(degrees: float, origin=(0.0, 0.0)) -> "Affine":
        """Counter-clockwise rotation (Y-up frame) by ``degrees`` about ``origin``."""
        t = math.radians(degrees)
        cs, sn = math.cos(t), math.sin(t)
        ox, oy = origin
        return (Affine.translation(-ox, -oy)
                .then(Affine(a=cs, b=sn, c=-sn, d=cs))
                .then(Affine.translation(ox, oy)))

    @staticmethod
    def skew(sx: float, sy: float, origin=(0.0, 0.0)) -> "Affine":
        """Shear: x += sx*y, y += sy*x (fractions, e.g. 0.2 = 20 %) about ``origin``."""
        ox, oy = origin
        return (Affine.translation(-ox, -oy)
                .then(Affine(a=1.0, b=sy, c=sx, d=1.0))
                .then(Affine.translation(ox, oy)))

    @staticmethod
    def mirror(horizontal: bool = True, origin=(0.0, 0.0)) -> "Affine":
        """Mirror left/right (``horizontal``) or top/bottom about ``origin``."""
        return Affine.scaling(-1.0, 1.0, origin) if horizontal else Affine.scaling(1.0, -1.0, origin)

    # -- algebra --------------------------------------------------------------
    def then(self, other: "Affine") -> "Affine":
        """Composition: apply ``self`` first, then ``other``."""
        o = other
        return Affine(
            a=o.a * self.a + o.c * self.b,
            b=o.b * self.a + o.d * self.b,
            c=o.a * self.c + o.c * self.d,
            d=o.b * self.c + o.d * self.d,
            e=o.a * self.e + o.c * self.f + o.e,
            f=o.b * self.e + o.d * self.f + o.f,
        )

    def apply(self, x: float, y: float) -> tuple[float, float]:
        return (self.a * x + self.c * y + self.e, self.b * x + self.d * y + self.f)

    def apply_vec(self, v) -> _Vec2:
        x, y = self.apply(v.x, v.y)
        return _Vec2(x, y)

    @property
    def det(self) -> float:
        return self.a * self.d - self.b * self.c

    def is_similarity(self, rel: float = 1e-9) -> bool:
        """True if the linear part is rotation * uniform scale (optionally mirrored)."""
        # columns (a,b) and (c,d) orthogonal and equal length
        l1 = math.hypot(self.a, self.b)
        l2 = math.hypot(self.c, self.d)
        dot = self.a * self.c + self.b * self.d
        scale = max(l1, l2, 1e-300)
        return abs(l1 - l2) <= rel * scale and abs(dot) <= rel * scale * scale

    def uniform_scale(self) -> float:
        return math.sqrt(abs(self.det))


def _arc_to_cubics(arc: CircularArc) -> list[CubicBezier]:
    """Exact-enough cubic approximation of a circular arc (≤90° pieces)."""
    from .vec import get_angle
    cx, cy = arc.center.x, arc.center.y
    r = abs(arc.radius)
    a0 = math.atan2(arc.p1.y - cy, arc.p1.x - cx)
    sweep = get_angle(_Vec2(arc.p1.x - cx, arc.p1.y - cy), _Vec2(arc.p2.x - cx, arc.p2.y - cy))
    # a full circle stored as p1 == p2 has zero measured sweep; use the radius sign
    if abs(sweep) < 1e-12 and math.hypot(arc.p1.x - arc.p2.x, arc.p1.y - arc.p2.y) < 1e-12:
        sweep = 2 * math.pi if arc.radius >= 0 else -2 * math.pi
    n = max(1, int(math.ceil(abs(sweep) / (math.pi / 2) - 1e-9)))
    step = sweep / n
    k = 4.0 / 3.0 * math.tan(step / 4.0)
    out: list[CubicBezier] = []
    prev = arc.p1.clone()
    for i in range(n):
        t0 = a0 + step * i
        t1 = t0 + step
        if i == n - 1:
            end = arc.p2.clone()
        else:
            end = _Vec2(cx + r * math.cos(t1), cy + r * math.sin(t1))
        c1 = _Vec2(cx + r * (math.cos(t0) - k * math.sin(t0)), cy + r * (math.sin(t0) + k * math.cos(t0)))
        c2 = _Vec2(cx + r * (math.cos(t1) + k * math.sin(t1)), cy + r * (math.sin(t1) - k * math.cos(t1)))
        out.append(CubicBezier(prev, end, c1, c2))
        prev = end
    return out


def transform_path(path: Path, m: Affine) -> None:
    """Apply ``m`` (a WORLD-space affine map) to ``path`` in place.

    The doc offset is baked into the points first (``docx = docy = 0`` after),
    so the result is exact regardless of the path's position.  Circular arcs
    stay arcs under similarity transforms (radius rescaled, winding sign
    flipped by mirrors); under non-uniform scale/skew they become cubics.
    """
    from .segments import Line as _Line
    w = Affine.translation(path.docx, -path.docy).then(m)
    sim = w.is_similarity()
    flip = w.det < 0
    s = w.uniform_scale()
    new_segs: list[Segment] = []
    for seg in path.segments:
        if isinstance(seg, CircularArc):
            if sim:
                new_segs.append(CircularArc(w.apply_vec(seg.p1), w.apply_vec(seg.p2),
                                            w.apply_vec(seg.center),
                                            (-seg.radius if flip else seg.radius) * s))
            else:
                for cb in _arc_to_cubics(seg):
                    new_segs.append(CubicBezier(w.apply_vec(cb.p1), w.apply_vec(cb.p2),
                                                w.apply_vec(cb.c1), w.apply_vec(cb.c2)))
        elif isinstance(seg, CubicBezier):
            new_segs.append(CubicBezier(w.apply_vec(seg.p1), w.apply_vec(seg.p2),
                                        w.apply_vec(seg.c1), w.apply_vec(seg.c2)))
        elif isinstance(seg, QuadBezier):
            new_segs.append(QuadBezier(w.apply_vec(seg.p1), w.apply_vec(seg.p2),
                                       w.apply_vec(seg.c1)))
        else:
            new_segs.append(_Line(w.apply_vec(seg.p1), w.apply_vec(seg.p2)))
    path.segments = new_segs
    path.docx = 0.0
    path.docy = 0.0


def translate_path(path: Path, dx: float, dy: float) -> None:
    """Move a path by (dx, dy) in world (Y-up) coordinates — cheap, via docx/docy."""
    path.docx += dx
    path.docy -= dy


def clone_path(path: Path) -> Path:
    return copy.deepcopy(path)
