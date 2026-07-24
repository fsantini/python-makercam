"""Cut parameters and G-code output configuration.

Unit model (faithful to the AS3 original — see CONTRACTS.md):
  * Geometry (paths, docx/docy, tooldiameter, roughingclearance) is in the
    document unit selected by :attr:`GcodeConfig.unit` ("in" or "cm").
  * The Z / feed parameters (safetyheight, stocksurface, targetdepth,
    stepdown, feedrate, plungerate) are emitted **verbatim** into the G-code.
  * When unit == "cm", the post-processor multiplies X/Y (and arc I/J) by 10
    to convert cm -> mm.  Z and feed values are NOT scaled.
Keep values in whatever unit you want emitted; the post-processor does not
convert them, it only rounds to :attr:`GcodeConfig.precision` decimals.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class GcodeConfig:
    """Global output settings (port of the relevant Global.* fields)."""

    unit: str = "in"        # "in" -> G20, "cm" -> G21 (and X/Y*10 -> mm)
    precision: int = 4      # Global.precision — decimals kept by toFixed
    tolerance: float = 0.001  # Global.tolerance — linearization deviation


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
