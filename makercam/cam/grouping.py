"""Split a set of paths into independent boundary groups (AS3 CutObject.group).

One group per outermost boundary together with every path nested inside it.
Containment follows ``CutPath.nestPaths`` (a path is inside another when its
first point lies inside the other's outline).
"""

from __future__ import annotations

from shapely.geometry import Point, Polygon


def _polygon(points):
    if len(points) < 3:
        return None
    poly = Polygon([(p.x, p.y) for p in points])
    if not poly.is_valid:
        poly = poly.buffer(0)
    if poly.is_empty or poly.area <= 0:
        return None
    return poly


def group_paths(paths, tolerance: float) -> list[list[int]]:
    n = len(paths)
    pts = [p.to_points(tolerance, world=True) for p in paths]
    polys = [_polygon(q) for q in pts]
    probes = []
    for i in range(n):
        if polys[i] is not None:
            probes.append(polys[i].representative_point())
        elif pts[i]:
            probes.append(Point(pts[i][0].x, pts[i][0].y))
        else:
            probes.append(None)

    def inside(j: int, i: int) -> bool:
        """True if path i is nested inside path j."""
        if i == j or polys[j] is None or probes[i] is None:
            return False
        if polys[i] is not None:
            a_i, a_j = polys[i].area, polys[j].area
            if a_j < a_i or (a_j == a_i and j > i):
                return False
        return polys[j].contains(probes[i])

    parents = [[j for j in range(n) if inside(j, i)] for i in range(n)]
    tops = [i for i in range(n) if not parents[i]]
    groups: dict[int, list[int]] = {t: [t] for t in tops}
    for i in range(n):
        if i in groups:
            continue
        owner = next((j for j in parents[i] if j in groups), None)
        if owner is None:  # defensive: attach to the first top boundary
            owner = parents[i][0]
            while owner not in groups and parents[owner]:
                owner = parents[owner][0]
        groups.setdefault(owner, [owner]).append(i)
    out = [sorted(g) for g in groups.values()]
    out.sort(key=lambda g: g[0])
    return out
