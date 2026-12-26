"""SVG -> ``geometry.Path`` import, built on the ``svgelements`` library.

Ported in spirit from ``SVGToPath.as`` / ``SVGLoader.as`` (see
``com/partkart/SVGToPath.as``), but not faithfully line-for-line: svgelements
already resolves transforms, units, and shape primitives (``rect``, ``circle``,
``ellipse``, ``line``, ``polyline``, ``polygon``, ``path``) down to absolute
segments, so the Flash-specific matrix/shape bookkeeping doesn't need porting.

Coordinate contract (CONTRACTS.md #1, #2): SVG is Y-down, pixel space; the
internal frame is Y-up, document units. The only conversion performed here is

    x_internal = x_px / resolution
    y_internal = -(y_px / resolution)

applied to every absolute point baked into the produced segments.  Each
``Path`` is emitted with ``docx = docy = 0`` (the shape's geometry is already
in absolute/world terms after the flip+scale).

Each SVG subpath (a run of segments between ``Move`` commands, or a whole
shape for primitives that only ever have one subpath) becomes one
``geometry.Path``. A ``<path d="...">`` with multiple ``M`` subpaths therefore
yields multiple ``Path`` objects -- consistent with ``geometry.Path`` modeling
a single loop (``closed`` is a single bool per object).
"""

from __future__ import annotations

import math

import io as _io

import svgelements as se

from ..geometry.path import Path
from ..geometry.segments import CircularArc, CubicBezier, Line, QuadBezier
from ..geometry.vec import Vec2, get_angle

__all__ = ["load_svg", "parse_svg"]

# Relative tolerance for treating an elliptical arc as circular (rx == ry).
_CIRCULAR_RTOL = 1e-6


def load_svg(path: str, resolution: float = 96.0) -> list[Path]:
    """Load an SVG file and return one ``Path`` per subpath/shape."""
    with open(path, "r", encoding="utf-8") as f:
        text = f.read()
    return parse_svg(text, resolution=resolution)


def parse_svg(svg_text: str, resolution: float = 96.0) -> list[Path]:
    """Parse SVG source and return one ``Path`` per subpath/shape.

    ``resolution`` is the px/document-unit scale (``Global.importres`` is
    72 px/inch in the AS3 original -- CONTRACTS.md #2).
    """
    # svgelements defaults to 96 ppi when resolving physical units (e.g.
    # width="1in"); pass our resolution through so a declared physical size
    # resolves against the same 72 px/in the rest of this module assumes
    # (CONTRACTS.md #2). Purely-numeric width/height/viewBox files are
    # unaffected since there's no physical unit to reconcile.
    svg = se.SVG.parse(_io.StringIO(svg_text), ppi=resolution)
    paths: list[Path] = []
    for element in svg.elements():
        if not isinstance(element, se.Shape):
            continue
        segments = list(element.segments())
        paths.extend(_convert_shape(segments, resolution))
    return paths


def _to_vec(pt, resolution: float) -> Vec2:
    return Vec2(pt.x / resolution, -(pt.y / resolution))


def _convert_shape(segs, resolution: float) -> list[Path]:
    """Split a shape's flattened segment list into subpaths at each Move."""
    subpaths: list[list] = []
    current: list | None = None
    for seg in segs:
        if type(seg).__name__ == "Move":
            if current is not None:
                subpaths.append(current)
            current = []
            continue
        if current is None:
            current = []
        current.append(seg)
    if current:
        subpaths.append(current)

    paths: list[Path] = []
    for sub in subpaths:
        p = _build_path(sub, resolution)
        if p is not None:
            paths.append(p)
    return paths


def _build_path(segs, resolution: float) -> Path | None:
    path = Path(segments=[], docx=0.0, docy=0.0, closed=False)
    for seg in segs:
        cls = type(seg).__name__
        if cls == "Close":
            if seg.start is not None and seg.end is not None and (
                abs(seg.start.x - seg.end.x) > 1e-9
                or abs(seg.start.y - seg.end.y) > 1e-9
            ):
                path.add_segment(Line(_to_vec(seg.start, resolution),
                                       _to_vec(seg.end, resolution)))
            path.closed = True
        elif cls == "Line":
            path.add_segment(Line(_to_vec(seg.start, resolution),
                                   _to_vec(seg.end, resolution)))
        elif cls == "QuadraticBezier":
            path.add_segment(QuadBezier(
                _to_vec(seg.start, resolution),
                _to_vec(seg.end, resolution),
                _to_vec(seg.control, resolution),
            ))
        elif cls == "CubicBezier":
            path.add_segment(CubicBezier(
                _to_vec(seg.start, resolution),
                _to_vec(seg.end, resolution),
                _to_vec(seg.control1, resolution),
                _to_vec(seg.control2, resolution),
            ))
        elif cls == "Arc":
            _add_arc(path, seg, resolution)
        # anything else (e.g. a stray Move) is ignored -- callers split on Move.

    if not path.segments and not path.closed:
        return None
    return path


def _add_arc(path: Path, seg, resolution: float) -> None:
    rx, ry = seg.rx, seg.ry
    if not rx or not ry:
        # Degenerate arc (zero radius): draw as a line, matching how a
        # zero-radius arc collapses per the SVG spec.
        path.add_segment(Line(_to_vec(seg.start, resolution),
                               _to_vec(seg.end, resolution)))
        return

    if abs(rx - ry) <= _CIRCULAR_RTOL * max(abs(rx), abs(ry)):
        # Circular: emit a single CircularArc, preserving winding via the
        # sign of radius (CONTRACTS.md #3).
        p1 = _to_vec(seg.start, resolution)
        p2 = _to_vec(seg.end, resolution)
        center = _to_vec(seg.center, resolution)
        radius = (abs(rx) + abs(ry)) / 2.0 / resolution
        # A CircularArc derives its sweep the short way round (get_angle), so
        # it cannot represent >= 180 deg.  Use svgelements' signed sweep
        # (Y-down -> negate for our Y-up frame) and split into < 180 deg pieces.
        sweep = -float(seg.sweep) if getattr(seg, "sweep", None) is not None else get_angle(
            Vec2(p1.x - center.x, p1.y - center.y), Vec2(p2.x - center.x, p2.y - center.y))
        n = max(1, int(math.ceil(abs(sweep) / (math.pi * 0.5) - 1e-9)))
        a0 = math.atan2(p1.y - center.y, p1.x - center.x)
        signed_radius = radius if sweep >= 0 else -radius
        prev = p1
        for i in range(1, n + 1):
            if i == n:
                nxt = p2
            else:
                a = a0 + sweep * i / n
                nxt = Vec2(center.x + radius * math.cos(a), center.y + radius * math.sin(a))
            path.add_segment(CircularArc(prev, nxt, center.clone(), signed_radius))
            prev = nxt
        return

    # Elliptical (rx != ry): subdivide into cubic beziers via svgelements'
    # own arc->cubic conversion, which preserves the curve shape closely.
    for cb in seg.as_cubic_curves():
        path.add_segment(CubicBezier(
            _to_vec(cb.start, resolution),
            _to_vec(cb.end, resolution),
            _to_vec(cb.control1, resolution),
            _to_vec(cb.control2, resolution),
        ))
