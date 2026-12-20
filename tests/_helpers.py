from makercam.geometry.path import Path
from makercam.geometry.segments import Line
from makercam.geometry.vec import Vec2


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
