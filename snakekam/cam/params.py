"""Cut parameters and G-code output configuration.

Unit model (see CONTRACTS.md §2 — SnakeKAM-Python is unit-explicit):
  * The document works natively in one unit, ``"in"`` or ``"mm"``.  ALL geometry
    and parameters are already in that unit; the post-processor emits them
    **verbatim** (rounded to :attr:`GcodeConfig.precision`) and only picks the
    header word: ``G20`` for inches, ``G21`` for millimetres.
  * This intentionally drops the AS3 ``"cm"`` model (which stored cm and
    multiplied X/Y by 10 at output).  Millimetres are native here — no scaling.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..defaults import default
from ..units import profile


@dataclass
class GcodeConfig:
    """Global output settings (port of the relevant Global.* fields).

    ``precision`` and ``tolerance`` default to the unit's :class:`UnitProfile`.
    """

    unit: str                       # "in" -> G20, "mm" -> G21 (coords verbatim, no scaling)
    precision: int | None = None    # decimals kept by toFixed
    tolerance: float | None = None  # linearization deviation, in ``unit``

    def __post_init__(self) -> None:
        p = profile(self.unit)
        if self.precision is None:
            self.precision = p.precision
        if self.tolerance is None:
            self.tolerance = p.tolerance


@dataclass(kw_only=True)
class CutParams:
    """Machining parameters shared by the cut operations (port of CutObject).

    Every length and rate is in ``unit``, which has no default, and neither have
    the sizes: get a filled-in set from :func:`default_params`.

    ``dir``: 1 = counter-clockwise, 2 = clockwise (climb vs conventional).
    ``outside``: profile only — cut on the outside (True) or inside (False).
    ``center``: drill only — use path centers as drill points.
    """

    unit: str                   # "in" | "mm"

    # positioning / Z (emitted verbatim, see module docstring)
    safetyheight: float
    stocksurface: float = 0.0
    targetdepth: float
    stepdown: float
    feedrate: float             # per minute
    plungerate: float           # per minute
    stepover: float = 0.4       # fraction of tool diameter, pocket only

    # geometry
    tooldiameter: float
    roughingclearance: float = 0.0

    # operation-specific
    outside: bool = True        # profile
    center: bool = True         # drill
    spacing: float = 0.0        # drill
    dir: int = 1                # 1 = CCW, 2 = CW

    name: str = "cut"
    # tool-library entry this toolpath was set up from (informational: the
    # values above are the per-toolpath copies and may differ from the tool)
    tool_id: str | None = None

    def __post_init__(self) -> None:
        profile(self.unit)      # raises ValueError for an unknown unit


def default_params(op: str, unit: str, name: str = "") -> CutParams:
    """The parameters a new ``op`` toolpath starts with, in ``unit``."""
    sizes = {k: default(k, unit) for k in ("safetyheight", "targetdepth", "stepdown",
                                           "feedrate", "plungerate", "tooldiameter")}
    return CutParams(unit=unit, spacing=sizes["tooldiameter"] * 2, name=name or op, **sizes)
