"""CAM layer: cut parameters, the loop-tree interface, and cut operations.

The loop-tree (:mod:`makercam.cam.loops`) is the **contract** between the CAM
offset code and the G-code post-processor.  CAM operations produce
:class:`~makercam.cam.loops.CutResult` objects; the post-processor consumes
them and emits nothing else.  Keep the two in sync via this module only.
"""

from .params import CutParams, GcodeConfig
from .loops import Loop, Tab, CutResult
from .ops import profile, pocket, follow, drill, offset_polygon

__all__ = [
    "CutParams", "GcodeConfig", "Loop", "Tab", "CutResult",
    "profile", "pocket", "follow", "drill", "offset_polygon",
]
