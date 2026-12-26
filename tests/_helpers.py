from functools import partial

from snakekam.cam import ops
from snakekam.cam.params import CutParams
from snakekam.geometry.path import Path
from snakekam.geometry.segments import Line
from snakekam.geometry.vec import Vec2


def square(x0=0.0, y0=0.0, size=1.0, closed=True) -> Path:
    a, b = Vec2(x0, y0), Vec2(x0 + size, y0)
    c, d = Vec2(x0 + size, y0 + size), Vec2(x0, y0 + size)
    segs = [Line(a, b), Line(b, c), Line(c, d), Line(d, a)]
    return Path(segments=segs, closed=closed)


def shoelace(loop):
    pts = [s.p1 for s in loop.seglist]
    n = len(pts)
    return sum(pts[i].x * pts[(i + 1) % n].y - pts[(i + 1) % n].x * pts[i].y
               for i in range(n)) / 2


def bounds(loop):
    xs = [s.p1.x for s in loop.seglist]
    ys = [s.p1.y for s in loop.seglist]
    return min(xs), min(ys), max(xs), max(ys)


TOLERANCE = 0.001       # inches

# The operations at the inch tolerance (override with ``tolerance=``).
profile, pocket, follow, drill = (partial(f, tolerance=TOLERANCE)
                                  for f in (ops.profile, ops.pocket, ops.follow, ops.drill))


def cut_params(**fields) -> CutParams:
    """Small round inch-sized parameters; pass ``unit="mm"`` to relabel the numbers."""
    return CutParams(**{**dict(unit="in", safetyheight=0.2, targetdepth=-0.1, stepdown=0.05,
                               feedrate=30.0, plungerate=10.0, tooldiameter=0.125), **fields})
