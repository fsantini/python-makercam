"""Auto-nesting (port of Nest.as / GeneticAlgorithm.as / Individual.as).

Pipeline
--------
1. :func:`build_parts` turns a :class:`~makercam.document.Document`'s toolpaths
   into :class:`NestPart`s (footprint = cut area incl. tool radius + gap/2,
   overlapping toolpaths optionally merged into one part).
2. :func:`nest_parts` (GUI-free) runs a genetic algorithm over part *order*; each
   order is decoded by a bottom-left-fill placement on a raster of the
   material boundary (the AS3 used Flash ``BitmapData``; here numpy masks and an
   FFT cross-correlation find the lowest-leftmost collision-free position).
   For each part every allowed rotation is tried and the one giving the
   smallest bounding box of the nest so far wins (as in AS3).
3. :func:`apply_nest` moves the source paths (one undo step).

Conventions
-----------
* World coordinates, Y-up (CONTRACTS.md §1).  Rasters have row 0 at the bottom
  (min Y), so "bottom-left" is lowest row, then lowest column.
* A :class:`Placement` means: rotate the part CCW by ``rotation_deg`` about the
  part's **reference point** (:attr:`NestPart.reference`, the centre of its
  footprint bounding box), then translate by ``(dx, dy)``.
* Rasters are *conservative* (a part cell is set when the cell touches the
  footprint; boundary cells are free only when fully inside), so placed parts
  never overlap and never leave the boundary, at the cost of up to ~1 pixel of
  extra clearance.  ``bitmap_size`` = pixels along the boundary's longer side.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Callable, Optional

import numpy as np
import shapely
from shapely import affinity
from shapely.geometry import Polygon, MultiPolygon, LineString, Point
from shapely.ops import unary_union

from .geometry.transform import Affine

Ring = list  # list[tuple[float, float]]


# ---------------------------------------------------------------------------
# data model
# ---------------------------------------------------------------------------
@dataclass
class NestPart:
    """One nestable part.

    ``footprint`` is a list of polygon rings (world coords) filled with the
    even-odd rule (a ring nested inside another is a hole).
    ``path_ids`` are the document paths moved with the part and
    ``toolpath_ids`` the toolpaths it represents (both empty for pure-geometry
    use).
    """

    id: int
    footprint: list
    path_ids: list = field(default_factory=list)
    toolpath_ids: list = field(default_factory=list)
    name: str = ""

    def geometry(self):
        return rings_to_geometry(self.footprint)

    @property
    def reference(self) -> tuple[float, float]:
        """Rotation pivot: centre of the footprint bounding box."""
        g = self.geometry()
        if g.is_empty:
            return (0.0, 0.0)
        x0, y0, x1, y1 = g.bounds
        return ((x0 + x1) / 2.0, (y0 + y1) / 2.0)


@dataclass
class Placement:
    """Rotate by ``rotation_deg`` (CCW) about the part reference, then translate."""

    part_id: int
    rotation_deg: float = 0.0
    dx: float = 0.0
    dy: float = 0.0
    placed: bool = False


@dataclass
class NestResult:
    placements: list                      # list[Placement], same order as input parts
    fitness: float = 0.0                  # total area of placed footprints
    utilization: float = 0.0              # fitness / boundary area (0..1)
    unplaced: list = field(default_factory=list)   # part ids that did not fit
    cancelled: bool = False
    evaluations: int = 0
    parts: list = field(default_factory=list)   # set by nest_document

    def placement_for(self, part_id: int) -> Optional[Placement]:
        for p in self.placements:
            if p.part_id == part_id:
                return p
        return None


def rings_to_geometry(rings):
    """Even-odd union of rings -> shapely geometry."""
    geom = None
    for r in rings:
        if len(r) < 3:
            continue
        poly = Polygon(r)
        if not poly.is_valid:
            poly = poly.buffer(0)
        geom = poly if geom is None else geom.symmetric_difference(poly)
    return geom if geom is not None else Polygon()


def geometry_to_rings(geom) -> list:
    rings = []
    polys = []
    if geom is None or geom.is_empty:
        return rings
    if isinstance(geom, Polygon):
        polys = [geom]
    elif hasattr(geom, "geoms"):
        polys = [g for g in geom.geoms if isinstance(g, Polygon)]
    for p in polys:
        if p.is_empty:
            continue
        rings.append([(float(x), float(y)) for x, y in p.exterior.coords[:-1]])
        for h in p.interiors:
            rings.append([(float(x), float(y)) for x, y in h.coords[:-1]])
    return rings


# ---------------------------------------------------------------------------
# genetic algorithm (port of Individual.as / GeneticAlgorithm.as)
# ---------------------------------------------------------------------------
class _Individual:
    __slots__ = ("genes", "fitness", "secondary", "data")

    def __init__(self, genes):
        self.genes = list(genes)
        self.fitness = None
        self.secondary = 0.0
        self.data = None

    def clone(self):
        return _Individual(self.genes)

    def mutate(self, p: float, rng: random.Random) -> int:
        """Swap gene i with a random other gene with probability p percent."""
        n = len(self.genes)
        if n < 2:
            return 0
        count = 0
        for i in range(n):
            if rng.random() * 100 < p:
                count += 1
                j = i
                while j == i:
                    j = int(round(rng.random() * (n - 1)))
                self.genes[i], self.genes[j] = self.genes[j], self.genes[i]
        return count

    def mate(self, other: "_Individual", rng: random.Random):
        n = len(self.genes)
        cut = int(round(rng.random() * ((n - 1) * 0.90)))
        g1 = self.genes[:cut]
        g2 = other.genes[:cut]
        s1, s2 = set(g1), set(g2)
        for g in other.genes:
            if g not in s1:
                g1.append(g)
        for g in self.genes:
            if g not in s2:
                g2.append(g)
        return _Individual(g1), _Individual(g2)


def _better(a: _Individual, b: _Individual) -> bool:
    """True when ``a`` ranks strictly before ``b`` (GeneticAlgorithm.sortByFitness)."""
    if abs(a.fitness - b.fitness) < 0.00001:
        return a.secondary > b.secondary
    return a.fitness > b.fitness


class _Cancel(Exception):
    pass


# ---------------------------------------------------------------------------
# raster placement
# ---------------------------------------------------------------------------
class _Mask:
    __slots__ = ("arr", "ox", "oy", "h", "w", "fft", "angle", "area")


class _Nester:
    def __init__(self, parts, boundary, angles, gap, bitmap_size, rng,
                 progress, cancelled):
        self.parts = parts
        self.rng = rng
        self.progress_cb = progress
        self.cancel_cb = cancelled
        self.angles = max(1, int(angles))
        self.step = 360.0 / self.angles

        bpoly = Polygon(boundary)
        if not bpoly.is_valid:
            bpoly = bpoly.buffer(0)
        self.bpoly = bpoly
        bx0, by0, bx1, by1 = bpoly.bounds
        self.bx0, self.by0 = bx0, by0
        longest = max(bx1 - bx0, by1 - by0)
        self.pix = longest / max(8, int(bitmap_size))
        self.W = int(math.ceil((bx1 - bx0) / self.pix))
        self.H = int(math.ceil((by1 - by0) / self.pix))
        self.margin = 0.7072 * self.pix
        xs = bx0 + (np.arange(self.W) + 0.5) * self.pix
        ys = by0 + (np.arange(self.H) + 0.5) * self.pix
        gx, gy = np.meshgrid(xs, ys)
        inner = bpoly.buffer(-self.margin)
        if inner.is_empty:
            free = np.zeros((self.H, self.W), dtype=bool)
        else:
            free = shapely.contains_xy(inner, gx.ravel(), gy.ravel()).reshape(self.H, self.W)
        self.base_occ = ~free
        self.boundary_area = bpoly.area

        half = gap / 2.0
        self.geoms = []
        self.refs = []
        self.areas = []
        for p in parts:
            g = p.geometry()
            if half > 0 and not g.is_empty:
                g = g.buffer(half, quad_segs=4)
            self.geoms.append(g)
            if g.is_empty:
                self.refs.append((0.0, 0.0))
            else:
                b = g.bounds
                self.refs.append(((b[0] + b[2]) / 2, (b[1] + b[3]) / 2))
            self.areas.append(0.0 if g.is_empty else g.area)
        self._masks: dict = {}
        self._fft_count = 0

        # progress bookkeeping
        self.evals_done = 0
        self.total_evals = 1
        self._last_prog = 0.0

    # -- helpers -------------------------------------------------------------
    def check_cancel(self):
        if self.cancel_cb is not None and self.cancel_cb():
            raise _Cancel()

    def report(self, frac: float):
        if self.progress_cb is not None:
            frac = min(1.0, max(self._last_prog, frac))
            self._last_prog = frac
            self.progress_cb(frac)

    def mask(self, idx: int, k: int) -> Optional[_Mask]:
        key = (idx, k)
        if key in self._masks:
            return self._masks[key]
        g = self.geoms[idx]
        m = None
        if not g.is_empty:
            ang = k * self.step
            rg = g if ang % 360 == 0 else affinity.rotate(g, ang, origin=self.refs[idx])
            b = rg.bounds
            pix = self.pix
            ox, oy = b[0] - pix, b[1] - pix
            w = int(math.ceil((b[2] - b[0]) / pix)) + 3
            h = int(math.ceil((b[3] - b[1]) / pix)) + 3
            if True:
                xs = ox + (np.arange(w) + 0.5) * pix
                ys = oy + (np.arange(h) + 0.5) * pix
                gx, gy = np.meshgrid(xs, ys)
                big = rg.buffer(self.margin, quad_segs=4)
                arr = shapely.contains_xy(big, gx.ravel(), gy.ravel()).reshape(h, w)
                rows = np.where(arr.any(axis=1))[0]
                cols = np.where(arr.any(axis=0))[0]
                if rows.size:
                    r0, r1, c0, c1 = rows[0], rows[-1], cols[0], cols[-1]
                    arr = arr[r0:r1 + 1, c0:c1 + 1]
                    m = _Mask()
                    m.arr = arr
                    m.h, m.w = arr.shape
                    m.ox = ox + c0 * pix       # world x of mask column 0 (rotated frame)
                    m.oy = oy + r0 * pix
                    m.fft = None
                    m.angle = ang
                    m.area = int(arr.sum())
        self._masks[key] = m
        return m

    def mask_fft(self, m: _Mask):
        if m.fft is None:
            if self._fft_count > 1500:
                for mm in self._masks.values():
                    if mm is not None:
                        mm.fft = None
                self._fft_count = 0
            pad = np.zeros((self.H, self.W), dtype=np.float32)
            pad[:m.h, :m.w] = m.arr
            m.fft = np.conj(np.fft.rfft2(pad)).astype(np.complex64)
            self._fft_count += 1
        return m.fft

    # -- evaluation ------------------------------------------------------------
    def evaluate(self, ind: _Individual) -> None:
        """Decode ``ind.genes`` (a part order) by bottom-left fill."""
        H, W = self.H, self.W
        occ = self.base_occ.copy()
        focc = None
        bbox = None  # (r0, r1, c0, c1) of placed cells
        data = {}
        fitness = 0.0
        n = len(ind.genes)
        for pos, idx in enumerate(ind.genes):
            self.check_cancel()
            self.report((self.evals_done + pos / max(1, n)) / self.total_evals)
            best = None
            for k in range(self.angles):
                m = self.mask(idx, k)
                if m is None or m.h > H or m.w > W:
                    continue
                if focc is None:
                    focc = np.fft.rfft2(occ.astype(np.float32))
                corr = np.fft.irfft2(focc * self.mask_fft(m), s=(H, W))
                valid = corr[:H - m.h + 1, :W - m.w + 1] < 0.5
                if not valid.any():
                    continue
                flat = int(np.argmax(valid.ravel()))
                r, c = divmod(flat, valid.shape[1])
                if bbox is None:
                    nb = (r, r + m.h - 1, c, c + m.w - 1)
                else:
                    nb = (min(bbox[0], r), max(bbox[1], r + m.h - 1),
                          min(bbox[2], c), max(bbox[3], c + m.w - 1))
                area = (nb[1] - nb[0] + 1) * (nb[3] - nb[2] + 1)
                if best is None or area < best[0]:
                    best = (area, k, r, c, nb, m)
            if best is None:
                continue
            _, k, r, c, nb, m = best
            occ[r:r + m.h, c:c + m.w] |= m.arr
            focc = None
            bbox = nb
            data[idx] = (k, r, c, m)
            fitness += self.areas[idx]
        ind.fitness = fitness
        if bbox is None:
            ind.secondary = 0.0
        else:
            ind.secondary = 100.0 / ((bbox[1] - bbox[0] + 1) * (bbox[3] - bbox[2] + 1))
        ind.data = data
        self.evals_done += 1

    def placement(self, idx: int, entry) -> Placement:
        k, r, c, m = entry
        # mask origin (rotated frame) -> grid cell (c, r) in boundary frame
        tx = self.bx0 + c * self.pix - m.ox
        ty = self.by0 + r * self.pix - m.oy
        return Placement(self.parts[idx].id, float(m.angle), float(tx), float(ty), True)


# ---------------------------------------------------------------------------
# public: GUI-free nesting
# ---------------------------------------------------------------------------
def nest_parts(parts, boundary, *, angles: int = 4, gap: float = 0.0,
               bitmap_size: int = 200, population: int = 10, generations: int = 10,
               seed: Optional[int] = None,
               progress: Optional[Callable[[float], None]] = None,
               cancelled: Optional[Callable[[], bool]] = None) -> NestResult:
    """Nest ``parts`` inside ``boundary`` (closed ring of ``(x, y)`` world points).

    ``gap`` is an extra clearance: every footprint is dilated by ``gap / 2``
    here (:func:`build_parts` already applies its own ``gap`` when building
    footprints — pass ``gap=0`` to ``nest_parts`` in that case, as
    :func:`nest_document` does).  ``angles`` allowed rotations are
    ``360/angles`` apart.  Cancelling returns the best solution found so far
    with ``cancelled=True``.
    """
    parts = list(parts)
    rng = random.Random(seed)
    n = len(parts)
    empty = NestResult([Placement(p.id) for p in parts],
                       unplaced=[p.id for p in parts])
    if n == 0:
        if progress:
            progress(1.0)
        return empty
    ns = _Nester(parts, boundary, angles, gap, bitmap_size, rng, progress, cancelled)
    population = max(2, int(population))
    generations = max(0, int(generations))
    if n < 2:
        generations = 0
    ns.total_evals = population + generations * (population - 1)

    # initial order: largest bounding-box area first (Nest.sortarea)
    def bbarea(i):
        g = ns.geoms[i]
        if g.is_empty:
            return 0.0
        b = g.bounds
        return (b[2] - b[0]) * (b[3] - b[1])

    order = sorted(range(n), key=lambda i: -bbarea(i))
    adam = _Individual(order)
    pop = [adam]
    while len(pop) < population:
        mu = adam.clone()
        mu.mutate(40, rng)
        pop.append(mu)

    best: Optional[_Individual] = None
    was_cancelled = False
    cache: dict = {}

    def run(ind):
        key = tuple(ind.genes)
        hit = cache.get(key)
        if hit is not None:
            ind.fitness, ind.secondary, ind.data = hit.fitness, hit.secondary, hit.data
            ns.evals_done += 1
            return
        ns.evaluate(ind)
        cache[key] = ind

    def consider(ind):
        nonlocal best
        if best is None or _better(ind, best):
            best = ind

    try:
        for ind in pop:
            run(ind)
            consider(ind)
        stale = 0
        for _gen in range(generations):
            ns.check_cancel()
            pop.sort(key=lambda i: (-i.fitness, -i.secondary))
            # AS3 sort: fitness desc (within 1e-5), then secondary desc
            new = [pop[0]]
            while len(new) < len(pop):
                male = _pick(pop, rng)
                female = male
                tries = 0
                while female is male and tries < 20:
                    female = _pick(pop, rng)
                    tries += 1
                c1, c2 = male.mate(female, rng)
                c1.mutate(5, rng)
                c2.mutate(5, rng)
                new.extend([c1, c2])
            pop = new[:len(pop)]
            before = best
            for ind in pop:
                if ind.fitness is None:
                    run(ind)
                    consider(ind)
            stale = stale + 1 if best is before else 0
            if stale >= 5 and best.fitness >= sum(ns.areas) - 1e-9:
                ns.evals_done += (generations - _gen - 1) * (population - 1)
                break
    except _Cancel:
        was_cancelled = True

    placements = [Placement(p.id) for p in parts]
    placed_area = 0.0
    unplaced = [p.id for p in parts]
    if best is not None and best.data is not None:
        unplaced = []
        for i, p in enumerate(parts):
            entry = best.data.get(i)
            if entry is None:
                unplaced.append(p.id)
            else:
                pl = ns.placement(i, entry)
                placements[i] = pl
        placed_area = best.fitness
    res = NestResult(placements, fitness=placed_area,
                     utilization=placed_area / ns.boundary_area if ns.boundary_area else 0.0,
                     unplaced=unplaced, cancelled=was_cancelled,
                     evaluations=ns.evals_done)
    if progress is not None and not was_cancelled:
        progress(1.0)
    return res


def _pick(pop, rng):
    """Rank-biased selection (GeneticAlgorithm.getRandomIndividual); pop sorted best-first."""
    n = len(pop)
    r = rng.random()
    maxprob = 2.0 / n
    level = 0.0
    for i in range(n):
        if level < r < level + maxprob:
            return pop[i]
        level += maxprob
        maxprob -= 2.0 / (n * n)
    return pop[0]


# ---------------------------------------------------------------------------
# Document adapter
# ---------------------------------------------------------------------------
def _loop_points(loop, docx, docy, tol):
    pts = []
    for seg in loop.seglist:
        for ln in seg.linearize(tol):
            if not pts:
                pts.append((ln.p1.x + docx, ln.p1.y - docy))
            pts.append((ln.p2.x + docx, ln.p2.y - docy))
    return pts


def _toolpath_geometry(doc, tp, gap):
    """Footprint (shapely) of one toolpath, dilated by tool radius + gap/2."""
    tol = doc.tolerance
    res = tp.result
    half_gap = gap / 2.0
    geom = None
    if res is not None and res.kind == "drill":
        r = res.tooldiameter / 2.0 + half_gap
        pts = [Point(p.x + res.docx, p.y - res.docy).buffer(r, quad_segs=8) for p in res.dlist]
        geom = unary_union(pts) if pts else None
    elif res is not None and res.rootpath is not None and res.rootpath.children:
        r = res.tooldiameter / 2.0 + half_gap
        pieces = []
        loops = res.rootpath.get_children()
        for lp in loops:
            pts = _loop_points(lp, res.docx, res.docy, tol)
            if len(pts) >= 2:
                pieces.append(LineString(pts).buffer(r, quad_segs=4))
        if res.kind in ("profile", "pocket"):
            for lp in res.rootpath.children:
                pts = _loop_points(lp, res.docx, res.docy, tol)
                if len(pts) >= 3:
                    poly = Polygon(pts)
                    if not poly.is_valid:
                        poly = poly.buffer(0)
                    pieces.append(poly.buffer(r, quad_segs=4))
        geom = unary_union(pieces) if pieces else None
    if geom is None or geom.is_empty:
        # fallback: outlines of the target paths
        pieces = []
        for pid in tp.target_ids:
            try:
                path = doc.get_path(pid)
            except KeyError:
                continue
            pts = [(p.x, p.y) for p in path.to_points(tol, world=True)]
            if len(pts) < 2:
                continue
            if path.closed and len(pts) >= 3:
                poly = Polygon(pts)
                if not poly.is_valid:
                    poly = poly.buffer(0)
                pieces.append(poly.buffer(half_gap) if half_gap > 0 else poly)
            else:
                pieces.append(LineString(pts).buffer(max(half_gap, tol), quad_segs=4))
        geom = unary_union(pieces) if pieces else None
    return geom


def build_parts(doc, *, gap: float = 0.0, group_overlapping: bool = True,
                group_profiles: bool = False) -> list:
    """Build nestable parts from ``doc.toolpaths`` (see module docs).

    Grouping follows ``Nest.initialize``: for host ``i`` and candidate ``j``,
    ``j`` is absorbed into ``i`` when their footprints overlap and ``j`` is not a
    profile operation (unless ``group_profiles``).
    """
    items = []   # [geom, [toolpaths]]
    for tp in doc.toolpaths:
        g = _toolpath_geometry(doc, tp, gap)
        if g is None or g.is_empty:
            continue
        items.append([g, [tp]])

    def groupable(entry):
        return group_profiles or entry[1][0].op != "profile"

    if group_overlapping:
        i = 0
        while i < len(items):
            j = 0
            while j < len(items):
                if i != j and groupable(items[j]) and items[i][0].intersects(items[j][0]):
                    items[i][0] = items[i][0].union(items[j][0])
                    items[i][1].extend(items[j][1])
                    del items[j]
                    if i >= j:
                        i -= 1
                    j -= 1
                j += 1
            i += 1

    parts = []
    boundary_id = doc.nest_boundary_id
    for geom, tps in items:
        seen = []
        for tp in tps:
            for pid in tp.target_ids:
                if pid != boundary_id and pid not in seen:
                    seen.append(pid)
        parts.append(NestPart(id=tps[0].id, footprint=geometry_to_rings(geom),
                              path_ids=seen, toolpath_ids=[t.id for t in tps],
                              name=tps[0].name))
    return parts


def boundary_ring(doc) -> list:
    """Validated boundary polygon of ``doc`` (raises ValueError like the AS3 dialogs)."""
    bid = doc.nest_boundary_id
    if bid is None or bid not in doc.path_ids():
        raise ValueError("Please specify a closed path to act as the material boundary")
    if not doc.is_closed(bid):
        raise ValueError("The selected path is not a closed path")
    pts = [(p.x, p.y) for p in doc.get_path(bid).to_points(doc.tolerance, world=True)]
    if len(pts) < 4:
        raise ValueError("The selected path is not a closed path")
    if pts[0] == pts[-1] or math.dist(pts[0], pts[-1]) < 1e-9:
        pts = pts[:-1]
    return pts


def apply_nest(doc, parts, result: NestResult, record: bool = True) -> list:
    """Move the source paths of every placed part; returns the moved path ids.

    One undo step (``"Nest"``).  A path shared by several parts moves once (with
    the first placed part that owns it); the boundary path never moves.
    """
    by_id = {p.id: p for p in parts}
    moved: list = []
    plan = []
    for pl in result.placements:
        if not pl.placed or pl.part_id not in by_id:
            continue
        part = by_id[pl.part_id]
        ids = [i for i in part.path_ids
               if i != doc.nest_boundary_id and i not in moved]
        if not ids:
            continue
        moved.extend(ids)
        m = Affine.rotation(pl.rotation_deg, part.reference).then(
            Affine.translation(pl.dx, pl.dy))
        plan.append((ids, m))
    if not plan:
        return []
    if record:
        doc.checkpoint("Nest")
    for ids, m in plan:
        doc.transform_paths(ids, m, label="Nest", record=False, regenerate=False)
    doc.paths_changed(moved)
    return moved


def nest_document(doc, *, angles: int = 4, gap: float = 0.0,
                  group_overlapping: bool = True, group_profiles: bool = False,
                  progress=None, cancelled=None, seed: Optional[int] = None,
                  population: int = 10, generations: int = 10) -> NestResult:
    """Nest the document's toolpaths in its boundary (does not modify ``doc``).

    Returns the result; call ``apply_nest(doc, parts, result)`` with the parts
    from :func:`build_parts` — or use :func:`nest_and_apply`.  Raises
    ``ValueError`` with the AS3 dialog wording when nesting is impossible.
    The returned result carries the parts as ``result.parts``.
    """
    boundary = boundary_ring(doc)
    if not doc.toolpaths:
        raise ValueError("At least 2 objects are required for nesting")
    parts = build_parts(doc, gap=gap, group_overlapping=group_overlapping,
                        group_profiles=group_profiles)
    if len(parts) < 2:
        raise ValueError("At least 2 objects are required for nesting")
    res = nest_parts(parts, boundary, angles=angles, gap=0.0,
                     bitmap_size=doc.prefs.nest_bitmap_size, population=population,
                     generations=generations, seed=seed, progress=progress,
                     cancelled=cancelled)
    res.parts = parts
    return res


def nest_and_apply(doc, **kw) -> NestResult:
    """``nest_document`` + ``apply_nest`` (skipped if cancelled before any solution)."""
    res = nest_document(doc, **kw)
    apply_nest(doc, res.parts, res)
    return res
