"""The loop-tree — the CAM -> PostProcessor interface.

A CAM operation produces a :class:`CutResult`.  Its ``rootpath`` is a container
:class:`Loop` whose descendants are the actual toolpath loops, arranged in a
containment tree (outer boundary contains its pockets, which contain islands,
etc.).  The post-processor walks this tree via :meth:`Loop.get_children` and
emits G-code from the loop segment lists.

Segment coordinates are **local** (Y-up); the post-processor applies
``x+docx`` / ``y-docy`` and any cm->mm scaling.  Reuse the geometry
:class:`~makercam.geometry.segments.Line` and
:class:`~makercam.geometry.segments.CircularArc` types as loop segments — the
post-processor keys on ``isinstance(seg, CircularArc)`` to emit arcs.

Do not change these shapes without updating the post-processor; this module is
the single source of truth for that contract.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from ..geometry.vec import Vec2
from ..geometry.segments import Segment


@dataclass
class Tab:
    """A holding tab on a loop (port of Tab.as).

    ``p1`` / ``p2`` must be the *same* Vec2 objects that appear as segment
    endpoints in the loop's ``seglist`` — the post-processor detects tab
    start/end by identity (``tab.p1 is seg.p1``).
    """

    location: float
    tabwidth: float
    tabheight: float
    diameter: float
    p1: Optional[Vec2] = None
    p2: Optional[Vec2] = None


@dataclass
class Loop:
    """A single closed toolpath loop plus its nested children.

    ``pocketdepth`` is the containment depth (0 = outer boundary, increasing
    inward), used by the pocket post-processor to decide plunge vs. linear
    transitions between concentric loops.
    """

    seglist: list[Segment] = field(default_factory=list)
    pocketdepth: int = 0
    tabs: list[Tab] = field(default_factory=list)
    children: list["Loop"] = field(default_factory=list)
    parent: Optional["Loop"] = None

    def add_child(self, loop: "Loop") -> None:
        loop.parent = self
        self.children.append(loop)

    def get_children(self) -> list["Loop"]:
        """Post-order DFS of descendant loops (port of CutPath.getChildren).

        Deepest loops first, then their ancestors; the container itself is not
        included.  This ordering is what the post-processor iterates.
        """
        result: list[Loop] = []
        for child in self.children:
            result.extend(child.get_children())
            result.append(child)
        return result

    def get_num_children(self) -> int:
        return len(self.children)


@dataclass
class CutResult:
    """A processed cut operation ready for post-processing (port of CutObject).

    ``kind`` is one of "profile", "pocket", "follow", "drill".  For "drill",
    ``dlist`` holds the drill points (local coords) and ``rootpath`` is unused.
    """

    kind: str
    name: str = "cut"
    docx: float = 0.0
    docy: float = 0.0
    tooldiameter: float = 0.125

    safetyheight: float = 0.2
    stocksurface: float = 0.0
    targetdepth: float = -0.1
    stepdown: float = 0.05
    feedrate: float = 30.0
    plungerate: float = 10.0

    rootpath: Loop = field(default_factory=Loop)
    dlist: list[Vec2] = field(default_factory=list)
    processed: bool = True
