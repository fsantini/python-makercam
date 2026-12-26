"""SnakeKAM project files: save / load (port of SVGWriter.as + loadCuts).

On-disk format: an SVG that renders anywhere, with the original MakerCAM
``<metadata><cutobject .../></metadata>`` block (so the Flash app can open it)
plus a namespaced extension (``xmlns:snakekam``) carrying what the original did
not have: exact parameters, tabs, unit, preferences, visibility, nest boundary,
exact arc centres.  See ``project_to_svg`` for details.

Original (AS3) parameter units, from ``SceneGraph.loadCutObject``:
  * ``unit="imperial"`` — everything in inches (feed/plunge in in/min).
  * ``unit="metric"`` — safetyheight/stocksurface/targetdepth/stepdown and
    feed/plunge in **mm**; tooldiameter/roughingclearance/spacing in **cm**.
"""

from __future__ import annotations

import dataclasses
import json
import re
import xml.etree.ElementTree as ET
from urllib.parse import quote, unquote
from xml.sax.saxutils import quoteattr

from ..cam.params import CutParams
from ..geometry.path import Path
from ..geometry.segments import CircularArc, CubicBezier, Line, QuadBezier
from ..geometry.vec import Vec2
from ..units import convert_params
from .svg_export import (fmt, path_element, svg_header, world_bounds)
from .svg_import import _convert_shape, parse_svg

__all__ = ["save_project", "project_to_svg", "load_project", "project_from_svg",
           "NS", "describe_project"]

NS = "urn:snakekam:project:1"
_SVG = "{http://www.w3.org/2000/svg}"
_MC = "{" + NS + "}"

_OP_TO_TYPE = {"profile": "profile", "pocket": "pocket",
               "follow": "followpath", "drill": "drill"}
_TYPE_TO_OP = {v: k for k, v in _OP_TO_TYPE.items()}
_PARAM_FIELDS = {f.name for f in dataclasses.fields(CutParams)}


def _b(v: bool) -> str:
    return "true" if v else "false"


# ---------------------------------------------------------------------------
# save
# ---------------------------------------------------------------------------
def _cutobject_xml(tp, unit: str, pid_names: dict[int, str]) -> str:
    p = tp.params
    metric = unit == "mm"
    ln = 0.1 if metric else 1.0          # AS3: tool dims in cm when metric
    a = [f'type="{_OP_TO_TYPE[tp.op]}"',
         f'unit="{"metric" if metric else "imperial"}"',
         f'name="{quote(tp.name, safe="")}"',
         f'safetyheight="{fmt(p.safetyheight)}"',
         f'stocksurface="{fmt(p.stocksurface)}"',
         f'targetdepth="{fmt(p.targetdepth)}"',
         f'stepover="{fmt(p.stepover)}"',
         f'stepdown="{fmt(p.stepdown)}"',
         f'feedrate="{fmt(p.feedrate)}"',
         f'plungerate="{fmt(p.plungerate)}"',
         f'tooldiameter="{fmt(p.tooldiameter * ln)}"',
         f'roughingclearance="{fmt(p.roughingclearance * ln)}"',
         f'outside="{_b(p.outside)}"',
         f'direction="{p.dir}"']
    if tp.op == "drill":
        a.append(f'center="{_b(p.center)}"')
        a.append(f'spacing="{fmt(p.spacing * ln)}"')
    # --- SnakeKAM extension (ignored by the original app) ---
    a.append("snakekam:params=" + quoteattr(json.dumps(dataclasses.asdict(p))))
    a.append(f'snakekam:visible="{_b(tp.visible)}"')
    if tp.tabs:
        tabs = {str(i): [[s.location, s.width, s.height] for s in specs]
                for i, specs in tp.tabs.items() if specs}
        if tabs:
            a.append("snakekam:tabs=" + quoteattr(json.dumps(tabs)))
    body = "".join(f"<path>{pid_names[i]}</path>\n"
                   for i in tp.target_ids if i in pid_names)
    return "<cutobject " + " ".join(a) + ">\n" + body + "</cutobject>\n"


def project_to_svg(doc) -> str:
    """Serialize ``doc`` (paths, toolpaths, tabs, prefs, unit) to SVG text."""
    items = [(pid, p) for pid, p in doc.items() if p.segments]
    paths = [p for _, p in items]
    pid_names = {pid: f"path{i}" for i, (pid, _) in enumerate(items)}

    b = world_bounds(paths, doc.tolerance) or (0.0, 0.0, 1.0, 1.0)
    w, h = b[2] - b[0], b[3] - b[1]
    origin = (b[0], b[3])

    parts = [svg_header(doc.unit, w, h, f" xmlns:snakekam='{NS}'")]
    parts.append("<metadata>")
    for tp in doc.toolpaths:
        if any(i in pid_names for i in tp.target_ids):
            parts.append(_cutobject_xml(tp, doc.unit, pid_names).rstrip("\n"))
    proj = [f'unit="{doc.unit}"', 'version="1"',
            f'origin-x="{fmt(origin[0])}"', f'origin-y="{fmt(origin[1])}"',
            "prefs=" + quoteattr(json.dumps(dataclasses.asdict(doc.prefs)))]
    if doc.nest_boundary_id in pid_names:
        proj.append(f'nest="{pid_names[doc.nest_boundary_id]}"')
    parts.append("<snakekam:project " + " ".join(proj) + "/>")
    parts.append("</metadata>")
    for pid, p in items:
        el = path_element(
            p, pid_names[pid], origin, doc.unit,
            extra=f"snakekam:docx='{fmt(p.docx)}' snakekam:docy='{fmt(p.docy)}' "
                  f"snakekam:closed='{_b(p.closed)}'",
            with_arcs=True)
        if el:
            parts.append(el)
    parts.append("</svg>")
    return "\n".join(parts) + "\n"


def save_project(doc, filename: str) -> None:
    """Write ``doc`` to ``filename`` as a SnakeKAM project SVG."""
    text = project_to_svg(doc)
    with open(filename, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    doc.modified = False


# ---------------------------------------------------------------------------
# load
# ---------------------------------------------------------------------------
_TOKEN = re.compile(r"[MmLlHhVvCcSsQqTtAaZz]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")


def _parse_own_d(d: str, arcs: list[tuple[float, float, float]],
                 closed_attr: bool) -> Path:
    """Parse our own absolute-command ``d`` (Y-down local) into a Y-up Path."""
    toks = _TOKEN.findall(d)
    path = Path(segments=[], closed=closed_attr)
    i = 0
    cmd = None
    cur: Vec2 | None = None
    arc_i = 0

    def num() -> float:
        nonlocal i
        v = float(toks[i])
        i += 1
        return v

    def pt() -> Vec2:
        x = num()
        y = num()
        return Vec2(x, -y)

    while i < len(toks):
        if toks[i].isalpha():
            cmd = toks[i]
            i += 1
            if cmd in "Zz":
                path.closed = True
                continue
        if cmd == "M":
            cur = pt()
            cmd = "L"          # implicit lineto after the first pair
        elif cmd == "L":
            p2 = pt()
            path.add_segment(Line(cur, p2))
            cur = p2
        elif cmd == "Q":
            c1 = pt()
            p2 = pt()
            path.add_segment(QuadBezier(cur, p2, c1))
            cur = p2
        elif cmd == "C":
            c1 = pt()
            c2 = pt()
            p2 = pt()
            path.add_segment(CubicBezier(cur, p2, c1, c2))
            cur = p2
        elif cmd == "A":
            rx, _ry, _rot, large, sweep = num(), num(), num(), num(), num()
            p2 = pt()
            if arc_i < len(arcs):
                cx, cy, r = arcs[arc_i]
                center, radius = Vec2(cx, cy), r
            else:
                center, radius = _arc_center(cur, p2, rx, large, sweep)
            arc_i += 1
            path.add_segment(CircularArc(cur, p2, center, radius))
            cur = p2
        else:  # unsupported command in a "own" file: skip a number to progress
            i += 1
    return path


def _arc_center(p1: Vec2, p2: Vec2, r: float, large: float, sweep: float):
    """Fallback centre for an SVG circular arc (internal Y-up points)."""
    import math
    mx, my = (p1.x + p2.x) / 2, (p1.y + p2.y) / 2
    dx, dy = p2.x - p1.x, p2.y - p1.y
    dist = math.hypot(dx, dy) or 1e-12
    h = math.sqrt(max(r * r - (dist / 2) ** 2, 0.0))
    nx, ny = -dy / dist, dx / dist
    ccw = not sweep           # SVG sweep=1 is CW in the Y-up frame
    sign = 1 if (bool(large) == ccw) else -1
    center = Vec2(mx + sign * h * nx, my + sign * h * ny)
    return center, (r if ccw else -r)


def _num(el, key, default=0.0) -> float:
    try:
        return float(el.get(key, default))
    except (TypeError, ValueError):
        return float(default)


def _as3_params(co, native_unit: str, doc_unit: str) -> CutParams:
    """Build CutParams from an original-format ``<cutobject>`` (see module doc)."""
    metric = co.get("unit") == "metric"
    ln = 10.0 if metric else 1.0      # cm -> mm for tool dims in metric files
    name = unquote(co.get("name", "")) or "unnamed operation"
    p = CutParams(
        unit="mm" if metric else "in",
        safetyheight=_num(co, "safetyheight"),
        stocksurface=_num(co, "stocksurface"),
        targetdepth=_num(co, "targetdepth"),
        stepover=_num(co, "stepover", 0.4),
        stepdown=_num(co, "stepdown"),
        feedrate=_num(co, "feedrate"),
        plungerate=_num(co, "plungerate"),
        tooldiameter=_num(co, "tooldiameter") * ln,
        roughingclearance=_num(co, "roughingclearance") * ln,
        outside=co.get("outside") == "true",
        center=co.get("center") == "true",
        spacing=_num(co, "spacing") * ln,
        dir=2 if co.get("direction") == "2" else 1,
        name=name)
    return p if p.unit == doc_unit else convert_params(p, doc_unit)


def _strip_metadata(text: str) -> str:
    return re.sub(r"<metadata\b.*?</metadata>", "", text,
                  flags=re.DOTALL | re.IGNORECASE)


def _read_root(text: str):
    if isinstance(text, bytes):
        text = text.decode("utf-8-sig")
    text = text.lstrip("\ufeff")
    return ET.fromstring(text.encode("utf-8")), text


def _children(meta, local):
    return [c for c in meta if c.tag in (_SVG + local, local)]


def describe_project(text: str) -> list[dict]:
    """Cheap sniff: the toolpaths stored in ``text`` (empty for a plain SVG)."""
    root, _ = _read_root(text)
    out = []
    for meta in root.iter(_SVG + "metadata"):
        for co in meta:
            if co.tag in (_SVG + "cutobject", "cutobject"):
                out.append({"op": _TYPE_TO_OP.get(co.get("type"), co.get("type")),
                            "name": unquote(co.get("name", "")),
                            "paths": [e.text for e in co if (e.text or "").strip()]})
    return out


def project_from_svg(text: str, unit: str | None = None,
                     import_dpi: float | None = None):
    """Build a ``Document`` from SVG text.

    SnakeKAM project files restore paths, toolpaths, tabs, unit and prefs.
    Files from the original app (``<cutobject>`` metadata only) load with their
    toolpaths converted to the document unit.  Plain SVGs load like an import.
    ``unit`` / ``import_dpi`` only matter for plain/original files (default
    ``"mm"`` / 96).
    """
    from ..document import Document, Preferences, TabSpec  # lazy: avoid cycle

    root, text = _read_root(text)
    metas = list(root.iter(_SVG + "metadata"))
    cutobjects = [c for m in metas for c in m
                  if c.tag in (_SVG + "cutobject", "cutobject")]
    proj = next((c for m in metas for c in m if c.tag == _MC + "project"), None)

    if proj is not None:
        return _load_own(root, proj, cutobjects, Document, Preferences, TabSpec,
                         import_dpi)

    dpi = import_dpi if import_dpi else 96.0
    if not cutobjects:
        doc = Document(unit=unit or "mm", import_dpi=dpi)
        doc.add_svg_paths(parse_svg(text, resolution=dpi))
        doc.clear_history()
        doc.modified = False
        return doc

    # ---- original MakerCAM (Flash) file ----
    doc_unit = unit or ("mm" if cutobjects[0].get("unit") == "metric" else "in")
    doc = Document(unit=doc_unit, import_dpi=dpi)
    import io
    import svgelements as se
    svg = se.SVG.parse(io.StringIO(_strip_metadata(text)), ppi=dpi)
    by_name: dict[str, list[int]] = {}
    for el in svg.elements():
        if not isinstance(el, se.Shape):
            continue
        ids = doc.add_svg_paths([p for p in _convert_shape(list(el.segments()), dpi)])
        if el.id:
            by_name.setdefault(str(el.id), []).extend(ids)
    for co in cutobjects:
        targets: list[int] = []
        for e in co:
            if e.tag in (_SVG + "path", "path") and (e.text or "").strip():
                targets.extend(by_name.get(e.text.strip(), []))
        op = _TYPE_TO_OP.get(co.get("type"))
        if not targets or op is None:
            continue
        params = _as3_params(co, co.get("unit"), doc_unit)
        _generate_exact(doc, op, params, targets)
    doc.clear_history()
    doc.modified = False
    return doc


def _generate_exact(doc, op, params, targets):
    """``doc.generate`` without re-splitting per boundary (one saved toolpath → one)."""
    sep = doc.prefs.separate_toolpaths
    doc.prefs.separate_toolpaths = False
    try:
        return doc.generate(op, params, targets, record=False)
    finally:
        doc.prefs.separate_toolpaths = sep


def _load_own(root, proj, cutobjects, Document, Preferences, TabSpec, import_dpi):
    unit = proj.get("unit", "in")
    doc = Document(unit=unit)
    try:
        pref_data = json.loads(proj.get("prefs", "{}"))
    except ValueError:
        pref_data = {}
    known = {f.name for f in dataclasses.fields(Preferences)}
    doc.prefs = Preferences(**{k: v for k, v in pref_data.items() if k in known})
    if import_dpi:
        doc.prefs.import_dpi = float(import_dpi)

    by_name: dict[str, int] = {}
    for el in root.iter(_SVG + "path"):
        pid_name = el.get("id")
        if pid_name is None or el.get(_MC + "docx") is None:
            continue
        arcs = []
        raw = el.get(_MC + "arcs")
        if raw:
            arcs = [tuple(float(v) for v in a.split(",")) for a in raw.split(";")]
        path = _parse_own_d(el.get("d", ""), arcs, el.get(_MC + "closed") == "true")
        path.docx = float(el.get(_MC + "docx", 0))
        path.docy = float(el.get(_MC + "docy", 0))
        by_name[pid_name] = doc.add_path(path)

    for co in cutobjects:
        targets = [by_name[e.text.strip()] for e in co
                   if e.tag in (_SVG + "path", "path") and (e.text or "").strip()
                   in by_name]
        op = _TYPE_TO_OP.get(co.get("type"))
        if not targets or op is None:
            continue
        raw = co.get(_MC + "params")
        if raw:
            data = json.loads(raw)
            data.setdefault("unit", unit)       # files saved before params had a unit
            params = CutParams(**{k: v for k, v in data.items() if k in _PARAM_FIELDS})
        else:
            params = _as3_params(co, co.get("unit"), unit)
        tp = _generate_exact(doc, op, params, targets)
        tp.name = unquote(co.get("name", "")) or tp.name
        tp.visible = co.get(_MC + "visible", "true") != "false"
        raw_tabs = co.get(_MC + "tabs")
        if raw_tabs:
            for idx, specs in json.loads(raw_tabs).items():
                doc.set_tabs(tp, int(idx), [TabSpec(*map(float, s)) for s in specs],
                             record=False)

    nest = proj.get("nest")
    if nest in by_name:
        doc.set_nest_boundary(by_name[nest])
    doc.clear_history()
    doc.modified = False
    return doc


def load_project(filename: str, unit: str | None = None,
                 import_dpi: float | None = None):
    """Load a SnakeKAM project, an original-app file, or a plain SVG."""
    with open(filename, "r", encoding="utf-8-sig") as f:
        text = f.read()
    return project_from_svg(text, unit=unit, import_dpi=import_dpi)
