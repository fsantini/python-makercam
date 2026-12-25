"""Cut parameters and G-code output configuration.

Unit model (see CONTRACTS.md §2 — MakerCAM-Python is unit-explicit):
  * The document works natively in one unit, ``"in"`` or ``"mm"``.  ALL geometry
    and parameters are already in that unit; the post-processor emits them
    **verbatim** (rounded to :attr:`GcodeConfig.precision`) and only picks the
    header word: ``G20`` for inches, ``G21`` for millimetres.
  * This intentionally drops the AS3 ``"cm"`` model (which stored cm and
    multiplied X/Y by 10 at output).  Millimetres are native here — no scaling.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class GcodeConfig:
    """Global output settings (port of the relevant Global.* fields)."""

    unit: str = "in"        # "in" -> G20, "mm" -> G21 (coords verbatim, no scaling)
    precision: int = 4      # decimals kept by toFixed (see units.UnitProfile)
    tolerance: float = 0.001  # linearization deviation (see units.UnitProfile)


@dataclass
class CutParams:
    """Machining parameters shared by the cut operations (port of CutObject).

    ``dir``: 1 = counter-clockwise, 2 = clockwise (climb vs conventional).
    ``outside``: profile only — cut on the outside (True) or inside (False).
    ``center``: drill only — use path centers as drill points.
    """

    # positioning / Z (emitted verbatim, see module docstring)
    safetyheight: float = 0.2
    stocksurface: float = 0.0
    targetdepth: float = -0.1
    stepdown: float = 0.05
    feedrate: float = 30.0
    plungerate: float = 10.0
    stepover: float = 0.4       # fraction of tool diameter, pocket only

    # geometry (document unit)
    tooldiameter: float = 0.125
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


def default_params(op: str, unit: str, name: str = "") -> CutParams:
    """AS3 dialog defaults (Main.as menuSelect) in ``unit``."""
    inch = unit == "in"
    tool = 0.125 if inch else 5.0
    return CutParams(
        safetyheight=0.125 if inch else 15.0,
        stocksurface=0.0,
        targetdepth=-0.76 if inch else -10.0,
        stepdown=0.03125 if inch else 1.5,
        stepover=0.4,
        feedrate=30.0 if inch else 1500.0,
        plungerate=10.0 if inch else 800.0,
        tooldiameter=tool,
        roughingclearance=0.0,
        outside=True,
        center=True,
        spacing=tool * 2,
        dir=1,
        name=name or op,
    )
