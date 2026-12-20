"""SVG geometry writer (port of the path half of ``SVGWriter.as``).

Coordinate mapping (CONTRACTS.md §1): the internal frame is Y-up and a path's
world position is ``(x + docx, y - docy)``.  SVG is Y-down, so a local point
``(x, y)`` is written as ``(x, -y)`` and each ``<path>`` carries
``transform="translate(docx - minx, docy + maxy)"`` where ``(minx, maxy)`` is
the top-left corner of the drawing's world bounds.  The result is an SVG whose
``viewBox`` starts at ``0 0`` and whose ``width``/``height`` are the physical
size in the document unit (``in`` or ``mm``).
"""

from __future__ import annotations

from xml.sax.saxutils import quoteattr

from ..geometry.path import Path
from ..geometry.segments import CircularArc, CubicBezier, Line, QuadBezier

__all__ = ["export_svg", "paths_to_svg", "fmt", "path_to_d", "svg_header",
           "world_bounds", "path_element"]


def fmt(x: float) -> str:
    """Shortest round-trip float text (no exponent surprises for SVG parsers)."""
    x = float(x)
    if x == 0:
        return "0"
    s = repr(x)
    if x == int(x) and abs(x) < 1e15:
        return str(int(x))
    return s


def _pt(p) -> str:
    return f"{fmt(p.x)} {fmt(-p.y)}"


def path_to_d(path: Path) -> tuple[str, list[tuple[float, float, float]]]:
    """SVG ``d`` string (local coords, Y flipped) and the exact arc data.

    The arc list holds ``(cx, cy, signed_radius)`` in the *internal* frame for
    every ``A`` command in order, so that a MakerCAM reader can restore arcs
    bit-exactly (SVG's endpoint parametrisation is ill-conditioned).
    """
    out: list[str] = []
    arcs: list[tuple[float, float, float]] = []
    cur = None
    for seg in path.segments:
        if cur is None or (cur.x != seg.p1.x or cur.y != seg.p1.y):
            out.append(f"M{_pt(seg.p1)}")
        if isinstance(seg, QuadBezier):
            out.append(f"Q{_pt(seg.c1)} {_pt(seg.p2)}")
        elif isinstance(seg, CubicBezier):
            out.append(f"C{_pt(seg.c1)} {_pt(seg.c2)} {_pt(seg.p2)}")
        elif isinstance(seg, CircularArc) and seg.radius:
            r = fmt(abs(seg.radius))
            sweep = 1 if seg.radius < 0 else 0
            out.append(f"A{r} {r} 0 0 {sweep} {_pt(seg.p2)}")
            arcs.append((seg.center.x, seg.center.y, seg.radius))
        else:
            out.append(f"L{_pt(seg.p2)}")
        cur = seg.p2
    if out and path.closed:
        out.append("Z")
    return " ".join(out), arcs


def world_bounds(paths: list[Path], tolerance: float):
    """``(minx, miny, maxx, maxy)`` over world-space bounds, or None."""
    boxes = [b for b in (p.bounds(tolerance) for p in paths) if b is not None]
    if not boxes:
        return None
    return (min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes))


def svg_header(unit: str, w: float, h: float, extra_ns: str = "") -> str:
    return ("<?xml version='1.0'?>\n"
            "<!DOCTYPE svg PUBLIC '-//W3C//DTD SVG 1.1//EN' "
            "'http://www.w3.org/Graphics/SVG/1.1/DTD/svg11.dtd'>\n"
            "<svg xmlns='http://www.w3.org/2000/svg' "
            f"xmlns:xlink='http://www.w3.org/1999/xlink'{extra_ns} "
            f"width='{fmt(w)}{unit}' height='{fmt(h)}{unit}' "
            f"viewBox='0 0 {fmt(w)} {fmt(h)}'>")


def path_element(path: Path, pid: str, origin: tuple[float, float], unit: str,
                 extra: str = "", with_arcs: bool = False) -> str | None:
    """One ``<path>`` element; None for an empty path.

    ``origin`` is ``(minx, maxy)`` of the drawing's world bounds.
    """
    d, arcs = path_to_d(path)
    if not d:
        return None
    sw = 0.02 if unit == "in" else 0.5
    tx, ty = path.docx - origin[0], path.docy + origin[1]
    attrs = (f"id={quoteattr(pid)} stroke='black' fill='none' "
             f"stroke-width='{fmt(sw)}' "
             f"transform='translate({fmt(tx)} {fmt(ty)})'")
    if extra:
        attrs += " " + extra
    if with_arcs and arcs:
        attrs += " makercam:arcs='" + ";".join(
            f"{fmt(a)},{fmt(b)},{fmt(c)}" for a, b, c in arcs) + "'"
    return f"<path {attrs} d='{d}'/>"


def paths_to_svg(paths: list[Path], unit: str, tolerance: float) -> str:
    """Plain SVG (geometry only) for ``paths`` given in ``unit``."""
    b = world_bounds(paths, tolerance)
    if b is None:
        b = (0.0, 0.0, 1.0, 1.0)
    w, h = b[2] - b[0], b[3] - b[1]
    origin = (b[0], b[3])
    parts = [svg_header(unit, w, h)]
    for i, p in enumerate(paths):
        el = path_element(p, f"path{i}", origin, unit)
        if el:
            parts.append(el)
    parts.append("</svg>")
    return "\n".join(parts) + "\n"


def export_svg(doc, filename: str, ids=None) -> int:
    """Write the geometry of ``doc`` (or only ``ids``) as a plain SVG.

    Returns the number of paths written.
    """
    wanted = None if ids is None else set(ids)
    paths = [p for pid, p in doc.items() if wanted is None or pid in wanted]
    text = paths_to_svg(paths, doc.unit, doc.tolerance)
    with open(filename, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    return len(paths)
